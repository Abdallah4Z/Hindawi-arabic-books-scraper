#!/usr/bin/env python3
"""
Final text formatter:
  1. Replace Eastern Arabic numerals (٠١٢٣٤٥٦٧٨٩) with Western numerals (0123456789)
  2. Collapse each book into a single line (newlines → spaces)
  3. Collapse multiple spaces into one

Reads from cleaned/ and writes to cleaned_oneline/
"""

import os
import re
from concurrent.futures import ProcessPoolExecutor, as_completed

# Arabic-Indic digits (U+0660–U+0669) and Persian/Extended Arabic-Indic digits (U+06F0–U+06F9)
EASTERN_NUMS = "٠١٢٣٤٥٦٧٨٩" + "۰۱۲۳۴۵۶۷۸۹"
WESTERN_NUMS = "0123456789" + "0123456789"
TRANS_TABLE = str.maketrans(EASTERN_NUMS, WESTERN_NUMS)


def process_file(src_path: str, dst_path: str) -> tuple[str, bool]:
    try:
        with open(src_path, "r", encoding="utf-8") as f:
            text = f.read()

        # 1. Replace Hindi numerals
        text = text.translate(TRANS_TABLE)

        # 2. Collapse newlines → spaces
        text = text.replace("\n", " ")
        text = text.replace("\r", " ")

        # 3. Collapse multiple spaces
        text = re.sub(r"\s+", " ", text)
        text = text.strip()

        if not text:
            return (src_path, False)

        os.makedirs(os.path.dirname(dst_path), exist_ok=True)
        with open(dst_path, "w", encoding="utf-8") as f:
            f.write(text)

        return (src_path, True)
    except Exception as exc:
        print(f"ERROR {src_path}: {exc}")
        return (src_path, False)


def find_txt_files(root: str) -> list[str]:
    files = []
    for dirpath, _, filenames in os.walk(root):
        for fname in filenames:
            if fname.endswith(".txt"):
                files.append(os.path.join(dirpath, fname))
    return files


def main():
    import argparse
    parser = argparse.ArgumentParser(description="Format cleaned texts to single line")
    parser.add_argument("input_dir", default="cleaned", nargs="?")
    parser.add_argument("output_dir", default="cleaned_oneline", nargs="?")
    parser.add_argument("--workers", type=int, default=os.cpu_count() or 4)
    args = parser.parse_args()

    files = find_txt_files(args.input_dir)
    print(f"Found {len(files)} files")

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

    print(f"Done!  Success: {success}  Empty/Failed: {fail}")


if __name__ == "__main__":
    main()
