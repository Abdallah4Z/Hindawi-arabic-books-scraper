#!/usr/bin/env python3
"""
Split existing scraped book files into individual sections.

Reads the one-file-per-book format produced by 02_scrape_books.py and splits
each book into separate section files + metadata.json.

Output structure:
  sections_from_books/{category}/{book_title}/{section_title}.txt
  sections_from_books/metadata.json

Usage:
  python 04_split_books.py ./raw_books ./sections_from_books --workers 8
"""

import argparse
import json
import os
import re
from concurrent.futures import ProcessPoolExecutor, as_completed


def sanitize_filename(name: str) -> str:
    name = re.sub(r'[<>:"/\\|?*]', "_", name)
    name = name.strip("._ ")
    if len(name) > 100:
        name = name[:100]
    return name or "section"


def parse_book(text: str) -> dict:
    """Parse a single book file into header + sections."""
    lines = text.splitlines()
    if not lines:
        return {"title": "", "author": "", "sections": []}

    # Book title = first non-empty line
    book_title = lines[0].strip()

    # Find author from header
    author = ""
    for line in lines[:50]:
        m = re.match(r"^المؤلف[:：]\s*(.+)$", line.strip())
        if m:
            author = m.group(1).strip()
            break

    # Find header boundary: line of exactly 40 dashes (or more, but at least 20)
    header_end_idx = None
    for i, line in enumerate(lines):
        if re.fullmatch(r"-{20,}", line.strip()):
            header_end_idx = i
            break

    if header_end_idx is None:
        # Fallback: if no clear boundary, try to find first section divider
        for i, line in enumerate(lines):
            if re.fullmatch(r"={20,}", line.strip()):
                if i > 2:  # not the title divider
                    header_end_idx = i - 1
                    break

    if header_end_idx is None:
        return {"title": book_title, "author": author, "sections": []}

    section_lines = lines[header_end_idx + 1:]

    # Split sections by separator lines of = (at least 20)
    raw_sections = []
    current = []
    for line in section_lines:
        if re.fullmatch(r"={20,}", line.strip()):
            if current:
                raw_sections.append(current)
                current = []
        else:
            current.append(line)
    if current:
        raw_sections.append(current)

    sections = []
    for sec_lines in raw_sections:
        # Strip leading/trailing blank lines
        while sec_lines and not sec_lines[0].strip():
            sec_lines.pop(0)
        while sec_lines and not sec_lines[-1].strip():
            sec_lines.pop()
        if not sec_lines:
            continue

        # First line = title
        title = sec_lines[0].strip()
        # Second line should be a - divider matching title length
        content_start = 1
        if len(sec_lines) > 1 and re.fullmatch(r"-+", sec_lines[1].strip()):
            content_start = 2

        content = "\n".join(sec_lines[content_start:]).strip()
        if title and content:
            sections.append({"title": title, "content": content})

    return {
        "title": book_title,
        "author": author,
        "sections": sections,
    }


def split_single_book(src_path: str, rel_dir: str, output_dir: str) -> dict | None:
    """Split one book file into sections. Returns metadata dict or None."""
    try:
        with open(src_path, "r", encoding="utf-8") as f:
            text = f.read()
    except Exception as exc:
        print(f"ERROR reading {src_path}: {exc}")
        return None

    parsed = parse_book(text)
    if not parsed["sections"]:
        print(f"WARNING: no sections found in {src_path}")
        return None

    book_dir_name = sanitize_filename(parsed["title"])
    cat_dir = sanitize_filename(rel_dir) if rel_dir else "uncategorized"
    book_dir = os.path.join(output_dir, cat_dir, book_dir_name)
    os.makedirs(book_dir, exist_ok=True)

    section_meta = []
    for sec in parsed["sections"]:
        sec_filename = f"{sanitize_filename(sec['title'])}.txt"
        sec_path = os.path.join(book_dir, sec_filename)
        with open(sec_path, "w", encoding="utf-8") as f:
            f.write(sec["content"])
        rel_path = os.path.relpath(sec_path, output_dir)
        section_meta.append({
            "title": sec["title"],
            "filename": sec_filename,
            "path": rel_path,
        })

    return {
        "title": parsed["title"],
        "author": parsed["author"],
        "category": rel_dir,
        "section_count": len(section_meta),
        "sections": section_meta,
    }


def find_txt_files(root: str) -> list[tuple[str, str]]:
    """Return list of (abs_path, rel_parent_dir) for all .txt files.
    Skips cleaned/ and test_ directories."""
    files = []
    skip_prefixes = ("cleaned", "test_")
    for dirpath, dirnames, filenames in os.walk(root):
        # Prevent descending into skip directories
        dirnames[:] = [d for d in dirnames if not d.startswith(skip_prefixes)]
        for fname in filenames:
            if fname.endswith(".txt"):
                abs_path = os.path.join(dirpath, fname)
                rel_parent = os.path.relpath(dirpath, root)
                if rel_parent == ".":
                    rel_parent = ""
                files.append((abs_path, rel_parent))
    return files


def main():
    parser = argparse.ArgumentParser(
        description="Split existing scraped book files into individual sections"
    )
    parser.add_argument("input_dir", help="Directory with raw book .txt files")
    parser.add_argument("output_dir", default="sections_from_books", nargs="?",
                        help="Output directory (default: sections_from_books)")
    parser.add_argument("--workers", type=int, default=os.cpu_count() or 4,
                        help="Parallel workers")
    args = parser.parse_args()

    files = find_txt_files(args.input_dir)
    print(f"Found {len(files)} book files")

    metadata = []
    success = 0
    fail = 0

    with ProcessPoolExecutor(max_workers=args.workers) as executor:
        futures = {
            executor.submit(split_single_book, path, rel, args.output_dir): path
            for path, rel in files
        }
        for future in as_completed(futures):
            result = future.result()
            if result:
                metadata.append(result)
                success += 1
            else:
                fail += 1

    meta_path = os.path.join(args.output_dir, "metadata.json")
    os.makedirs(args.output_dir, exist_ok=True)
    with open(meta_path, "w", encoding="utf-8") as f:
        json.dump(metadata, f, ensure_ascii=False, indent=2)

    print(f"\nMetadata saved to {meta_path}")
    print(f"Done!  Success: {success}  Failed: {fail}  Total sections: {sum(b['section_count'] for b in metadata)}")


if __name__ == "__main__":
    main()
