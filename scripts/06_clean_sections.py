#!/usr/bin/env python3
"""
Section-level text cleaner for Hindawi scraper output.
Applies the full cleaning pipeline to every section .txt file:
  - Remove scraper artifacts (headers, dividers, legal notices)
  - Remove English / Latin text
  - Remove tashkeel and tatweel
  - Normalize Arabic letters (أ→ا, ة→ه, ى→ي)
  - Deduplicate exact lines and near-duplicate paragraphs (فرهس)
  - Replace Eastern Arabic numerals with Western 0-9
  - Collapse each section to a single line

Reads from sections/ and writes to cleaned_sections/ (same tree + metadata.json).
"""

import argparse
import json
import os
import re
import unicodedata
from concurrent.futures import ProcessPoolExecutor, as_completed
from difflib import SequenceMatcher

# ── Constants ──────────────────────────────────────────────────────

TASHKEEL = re.compile(
    "["
    "\u064B-\u065F"
    "\u0670"
    "\u0640"
    "]",
    re.UNICODE,
)

# Eastern numerals: Arabic-Indic + Persian/Extended Arabic-Indic
EASTERN_NUMS = "٠١٢٣٤٥٦٧٨٩" + "۰۱۲۳۴۵۶۷۸۹"
WESTERN_NUMS = "0123456789" + "0123456789"
NUM_TRANS = str.maketrans(EASTERN_NUMS, WESTERN_NUMS)

# Known structural markers to strip entirely
_SKIP_LINES = {
    "نبذة عن الكتاب:",
    "هذه النسخة من الكتاب صادرة ومتاحة مجانًا بموجب اتفاق قانوني بين مؤسسة هنداوي وأسرة السيد الأستاذ توفيق الحكيم.",
    "هذه النسخة من الكتاب صادرة ومتاحة مجانًا من مؤسسة هنداوي بشكل قانوني؛ حيث إن نص الكتاب يقع في نطاق الملكية العامة تبعًا لقوانين الملكية الفكرية.",
    "هذه الترجمة العربية صادرة ومتاحة مجانًا من مؤسسة هنداوي بشكل قانوني؛ حيث إن نص العمل الأصلي يقع في نطاق الملكية العامة تبعًا لقوانين الملكية الفكرية.",
    "هذه النسخة من الكتاب صادرة ومتاحة مجانًا بموجب اتفاق قانوني بين مؤسسة هنداوي والناشر الأصلي.",
    "(ستار)",
}


# ── Cleaning functions ─────────────────────────────────────────────

def remove_scraper_artifacts(text: str) -> str:
    lines = []
    for line in text.splitlines():
        stripped = line.strip()
        if re.fullmatch(r"[=\-_*#\.]+", stripped):
            continue
        if stripped in _SKIP_LINES:
            continue
        if "هذه النسخة من الكتاب صادرة ومتاحة مجانًا" in stripped:
            continue
        if "هذه الترجمة العربية صادرة ومتاحة مجانًا" in stripped:
            continue
        if re.match(r"^(المؤلف|الكاتب|تأليف)[:：]", stripped):
            continue
        lines.append(line)
    return "\n".join(lines)


def remove_latin(text: str) -> str:
    text = re.sub(r"[A-Za-z]+(?:\s+[A-Za-z]+)*", " ", text)
    text = re.sub(r"[A-Za-z]", "", text)
    return text


def normalize_arabic(text: str) -> str:
    text = TASHKEEL.sub("", text)
    text = text.replace("أ", "ا")
    text = text.replace("إ", "ا")
    text = text.replace("آ", "ا")
    text = text.replace("ٱ", "ا")
    text = text.replace("ى", "ي")
    text = text.replace("ة", "ه")
    return text


def is_mostly_arabic(line: str, threshold: float = 0.6) -> bool:
    chars = [c for c in line if c.isalpha()]
    if not chars:
        if any("\u0600" <= c <= "\u06FF" for c in line):
            return True
        return False
    arabic_count = sum(1 for c in chars if "\u0600" <= c <= "\u06FF")
    return (arabic_count / len(chars)) >= threshold


def dedup_exact_lines(text: str) -> str:
    seen = set()
    result = []
    for line in text.splitlines():
        key = re.sub(r"\s+", " ", line.strip())
        if key in seen:
            continue
        seen.add(key)
        result.append(line)
    return "\n".join(result)


def paragraph_similarity(p1: str, p2: str) -> float:
    w1 = set(p1.split())
    w2 = set(p2.split())
    if not w1 or not w2:
        return 0.0
    return len(w1 & w2) / max(len(w1), len(w2))


def dedup_near_paragraphs(text: str, threshold: float = 0.85) -> str:
    paragraphs = text.split("\n\n")
    filtered = []
    for para in paragraphs:
        para = para.strip()
        if not para:
            continue
        is_dup = any(paragraph_similarity(para, prev) >= threshold for prev in filtered[-10:])
        if not is_dup:
            filtered.append(para)
    return "\n\n".join(filtered)


def clean_whitespace(text: str) -> str:
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    lines = [ln.strip() for ln in text.splitlines()]
    lines = [ln for ln in lines if ln]
    return "\n".join(lines)


def replace_numerals(text: str) -> str:
    return text.translate(NUM_TRANS)


def collapse_to_line(text: str) -> str:
    text = text.replace("\n", " ").replace("\r", " ")
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def clean_section(text: str) -> str:
    text = remove_scraper_artifacts(text)
    text = remove_latin(text)
    text = normalize_arabic(text)

    lines = [ln for ln in text.splitlines() if is_mostly_arabic(ln)]
    text = "\n".join(lines)

    text = clean_whitespace(text)
    text = dedup_exact_lines(text)
    text = dedup_near_paragraphs(text)
    text = clean_whitespace(text)
    text = replace_numerals(text)
    text = collapse_to_line(text)
    return text


# ── File processing ────────────────────────────────────────────────

def find_txt_files(root: str) -> list[str]:
    files = []
    for dirpath, _, filenames in os.walk(root):
        for fname in filenames:
            if fname.endswith(".txt"):
                files.append(os.path.join(dirpath, fname))
    return files


def process_file(src_path: str, dst_path: str) -> tuple[str, bool]:
    try:
        with open(src_path, "r", encoding="utf-8") as f:
            raw = f.read()
        cleaned = clean_section(raw)
        if not cleaned:
            return (src_path, False)
        os.makedirs(os.path.dirname(dst_path), exist_ok=True)
        with open(dst_path, "w", encoding="utf-8") as f:
            f.write(cleaned)
        return (src_path, True)
    except Exception as exc:
        print(f"ERROR {src_path}: {exc}")
        return (src_path, False)


def update_metadata(src_meta_path: str, dst_dir: str) -> dict:
    """Read source metadata and update paths for cleaned output."""
    with open(src_meta_path, "r", encoding="utf-8") as f:
        meta = json.load(f)

    for book in meta:
        for sec in book.get("sections", []):
            old_path = sec["path"]
            sec["path"] = old_path  # relative path stays the same inside the new root

    return meta


def main():
    parser = argparse.ArgumentParser(description="Clean section-level Hindawi texts")
    parser.add_argument("input_dir", default="sections", nargs="?",
                        help="Directory with raw section .txt files")
    parser.add_argument("output_dir", default="cleaned_sections", nargs="?",
                        help="Directory to write cleaned files")
    parser.add_argument("--workers", type=int, default=os.cpu_count() or 4,
                        help="Parallel workers (default: CPU count)")
    args = parser.parse_args()

    files = find_txt_files(args.input_dir)
    print(f"Found {len(files)} section files")

    tasks = []
    for src in files:
        rel = os.path.relpath(src, args.input_dir)
        dst = os.path.join(args.output_dir, rel)
        tasks.append((src, dst))

    success = 0
    fail = 0
    with ProcessPoolExecutor(max_workers=args.workers) as executor:
        futures = {executor.submit(process_file, s, d): s for s, d in tasks}
        for future in as_completed(futures):
            _, ok = future.result()
            if ok:
                success += 1
            else:
                fail += 1

    # Copy/update metadata
    src_meta = os.path.join(args.input_dir, "metadata.json")
    if os.path.exists(src_meta):
        meta = update_metadata(src_meta, args.output_dir)
        dst_meta = os.path.join(args.output_dir, "metadata.json")
        with open(dst_meta, "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False, indent=2)
        print(f"Metadata saved to {dst_meta}")

    print(f"\nDone!  Cleaned: {success}  Empty/Failed: {fail}")


if __name__ == "__main__":
    main()
