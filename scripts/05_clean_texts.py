#!/usr/bin/env python3
"""
Hindawi Text Cleaner
Cleans scraped .txt files from Hindawi.org by:
  - Removing English text and Latin characters
  - Removing tashkeel (Arabic diacritics)
  - Removing tatweel (kashida)
  - Normalizing Arabic letters (alef variants, ta marbuta, alef maksura)
  - Removing structural scraper artifacts (headers, dividers, metadata)
  - Deduplicating exact lines and near-duplicate paragraphs (فرهس)
  - Collapsing whitespace
"""

import argparse
import os
import re
import unicodedata
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
from difflib import SequenceMatcher

# ── Arabic Unicode helpers ─────────────────────────────────────────

# Arabic letters base range
ARABIC_LETTERS = frozenset(
    "ابتثجحخدذرزسشصضطظعغفقكلمنهوي"
)

# Diacritics / tashkeel to remove
TASHKEEL = re.compile(
    "["
    "\u064B-\u065F"   # fatha, damma, kasra, shadda, sukun, etc.
    "\u0670"          # dagger alef
    "\u0640"          # tatweel (kashida)
    "]",
    re.UNICODE,
)

# Arabic punctuation to keep (basic set)
ARABIC_PUNCT_KEEP = frozenset("،؛؟!.\n ")


def normalize_arabic(text: str) -> str:
    """Normalize Arabic characters."""
    # Strip diacritics and tatweel
    text = TASHKEEL.sub("", text)

    # Normalize various alef forms
    text = text.replace("أ", "ا")
    text = text.replace("إ", "ا")
    text = text.replace("آ", "ا")
    text = text.replace("ٱ", "ا")

    # Normalize alef maksura to ya
    text = text.replace("ى", "ي")

    # Normalize ta marbuta to ha
    text = text.replace("ة", "ه")

    return text


def remove_latin(text: str) -> str:
    """Remove Latin/English characters while keeping Arabic and numbers."""
    # Remove isolated Latin words but keep Arabic and Eastern Arabic numerals
    # Strategy: replace whole words that are purely Latin with space
    text = re.sub(r"[A-Za-z]+(?:\s+[A-Za-z]+)*", " ", text)
    # Also remove stray Latin characters and common symbols
    text = re.sub(r"[A-Za-z]", "", text)
    return text


def remove_scraper_artifacts(text: str) -> str:
    """Remove structural artifacts left by the scraper."""
    lines = text.splitlines()
    cleaned = []
    skip_until_divider = False

    for line in lines:
        stripped = line.strip()

        # Skip divider lines made of =, -, *, #, etc.
        if re.fullmatch(r"[=\-_*#\.]+", stripped):
            continue

        # Skip known structural markers
        if stripped in {
            "نبذة عن الكتاب:",
            "هذه النسخة من الكتاب صادرة ومتاحة مجانًا بموجب اتفاق قانوني بين مؤسسة هنداوي وأسرة السيد الأستاذ توفيق الحكيم.",
            "هذه النسخة من الكتاب صادرة ومتاحة مجانًا من مؤسسة هنداوي بشكل قانوني؛ حيث إن نص الكتاب يقع في نطاق الملكية العامة تبعًا لقوانين الملكية الفكرية.",
            "هذه الترجمة العربية صادرة ومتاحة مجانًا من مؤسسة هنداوي بشكل قانوني؛ حيث إن نص العمل الأصلي يقع في نطاق الملكية العامة تبعًا لقوانين الملكية الفكرية.",
            "هذه النسخة من الكتاب صادرة ومتاحة مجانًا بموجب اتفاق قانوني بين مؤسسة هنداوي والناشر الأصلي.",
            "(ستار)",
        }:
            continue

        # Skip Hindawi legal lines
        if "هذه النسخة من الكتاب صادرة ومتاحة مجانًا" in stripped:
            continue
        if "هذه الترجمة العربية صادرة ومتاحة مجانًا" in stripped:
            continue

        # Skip title / author metadata lines that appear at the top
        if re.match(r"^(المؤلف|الكاتب|تأليف)[:：]", stripped):
            continue

        # Skip "الفصل" lines that are just headers repeated by scraper
        # We keep section content but not pure headers if they're duplicated below
        # (handled by dedup later)

        cleaned.append(line)

    return "\n".join(cleaned)


def clean_whitespace(text: str) -> str:
    """Collapse multiple spaces/newlines and strip."""
    # Normalize spaces
    text = re.sub(r"[ \t]+", " ", text)
    # Collapse 3+ newlines to 2
    text = re.sub(r"\n{3,}", "\n\n", text)
    # Remove lines that are only spaces
    lines = [ln.strip() for ln in text.splitlines()]
    lines = [ln for ln in lines if ln]
    return "\n".join(lines)


def is_mostly_arabic(line: str, threshold: float = 0.6) -> bool:
    """Check if a line has enough Arabic content to keep."""
    chars = [c for c in line if c.isalpha()]
    if not chars:
        # Keep lines with Arabic numerals or punctuation
        if any("\u0600" <= c <= "\u06FF" for c in line):
            return True
        return False
    arabic_count = sum(1 for c in chars if "\u0600" <= c <= "\u06FF")
    return (arabic_count / len(chars)) >= threshold


def dedup_exact_lines(text: str) -> str:
    """Remove repeated exact lines while preserving order."""
    seen = set()
    result = []
    for line in text.splitlines():
        # Normalize for dedup comparison
        key = re.sub(r"\s+", " ", line.strip())
        if key in seen:
            continue
        seen.add(key)
        result.append(line)
    return "\n".join(result)


def paragraph_similarity(p1: str, p2: str) -> float:
    """Simple word-based similarity between two paragraphs."""
    w1 = set(p1.split())
    w2 = set(p2.split())
    if not w1 or not w2:
        return 0.0
    inter = len(w1 & w2)
    return inter / max(len(w1), len(w2))


def dedup_near_paragraphs(text: str, threshold: float = 0.85) -> str:
    """Remove near-duplicate paragraphs (فرهس) using a sliding window."""
    paragraphs = text.split("\n\n")
    filtered = []
    for para in paragraphs:
        para = para.strip()
        if not para:
            continue
        # Check against last few paragraphs (window of 10)
        is_dup = False
        for prev in filtered[-10:]:
            if paragraph_similarity(para, prev) >= threshold:
                is_dup = True
                break
        if not is_dup:
            filtered.append(para)
    return "\n\n".join(filtered)


def clean_text(text: str) -> str:
    """Full cleaning pipeline."""
    # 1. Remove scraper artifacts
    text = remove_scraper_artifacts(text)

    # 2. Remove English / Latin
    text = remove_latin(text)

    # 3. Normalize Arabic
    text = normalize_arabic(text)

    # 4. Filter out lines that are not mostly Arabic
    lines = []
    for line in text.splitlines():
        if is_mostly_arabic(line):
            lines.append(line)
    text = "\n".join(lines)

    # 5. Clean whitespace
    text = clean_whitespace(text)

    # 6. Exact line dedup
    text = dedup_exact_lines(text)

    # 7. Near-duplicate paragraph dedup (فرهس)
    text = dedup_near_paragraphs(text)

    # 8. Final whitespace cleanup
    text = clean_whitespace(text)

    return text


# ── File I/O ───────────────────────────────────────────────────────

def find_txt_files(root: str) -> list[str]:
    files = []
    for dirpath, _, filenames in os.walk(root):
        for fname in filenames:
            if fname.endswith(".txt"):
                files.append(os.path.join(dirpath, fname))
    return files


def process_file(src_path: str, dst_path: str) -> tuple[str, bool]:
    """Clean a single file and write to destination. Returns (path, success)."""
    try:
        with open(src_path, "r", encoding="utf-8") as f:
            raw = f.read()

        cleaned = clean_text(raw)

        # Skip empty outputs
        if not cleaned.strip():
            return (src_path, False)

        os.makedirs(os.path.dirname(dst_path), exist_ok=True)
        with open(dst_path, "w", encoding="utf-8") as f:
            f.write(cleaned)

        return (src_path, True)
    except Exception as exc:
        print(f"ERROR processing {src_path}: {exc}")
        return (src_path, False)


def main():
    parser = argparse.ArgumentParser(description="Clean Hindawi scraped text files")
    parser.add_argument("input_dir", help="Directory containing raw .txt files")
    parser.add_argument("output_dir", help="Directory to write cleaned files")
    parser.add_argument("--workers", type=int, default=os.cpu_count() or 4,
                        help="Parallel workers (default: CPU count)")
    args = parser.parse_args()

    files = find_txt_files(args.input_dir)
    print(f"Found {len(files)} .txt files")

    # Build destination paths preserving relative structure
    tasks = []
    for src in files:
        rel = os.path.relpath(src, args.input_dir)
        dst = os.path.join(args.output_dir, rel)
        tasks.append((src, dst))

    success = 0
    fail = 0

    with ProcessPoolExecutor(max_workers=args.workers) as executor:
        futures = {executor.submit(process_file, src, dst): (src, dst)
                   for src, dst in tasks}
        for future in as_completed(futures):
            path, ok = future.result()
            if ok:
                success += 1
            else:
                fail += 1
                print(f"EMPTY/FAILED: {path}")

    print(f"\nDone!  Cleaned: {success}  Empty/Failed: {fail}")


if __name__ == "__main__":
    main()
