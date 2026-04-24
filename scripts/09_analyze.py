#!/usr/bin/env python3
"""
Analyze cleaned section files.
Outputs character-count statistics and a histogram.

Usage:
  python 09_analyze.py /path/to/cleaned_sections
"""

import argparse
import json
import os
import statistics
from collections import Counter


def analyze(input_dir: str):
    files = []
    for dirpath, _, filenames in os.walk(input_dir):
        for fname in filenames:
            if fname.endswith(".txt"):
                files.append(os.path.join(dirpath, fname))

    print(f"Found {len(files)} section files\n")

    char_counts = []
    short_sections = []  # < 500 chars
    empty_files = []

    for path in files:
        try:
            with open(path, "r", encoding="utf-8") as f:
                text = f.read()
        except Exception as exc:
            print(f"  ERROR reading {path}: {exc}")
            continue

        n = len(text)
        char_counts.append(n)

        if n == 0:
            empty_files.append(path)
        elif n < 500:
            short_sections.append((path, n))

    if not char_counts:
        print("No files found!")
        return

    total_chars = sum(char_counts)
    mean_len = statistics.mean(char_counts)
    median_len = statistics.median(char_counts)
    try:
        stdev_len = statistics.stdev(char_counts)
    except statistics.StatisticsError:
        stdev_len = 0.0

    min_len = min(char_counts)
    max_len = max(char_counts)

    # Histogram buckets
    buckets = [0, 100, 250, 500, 1000, 2000, 5000, 10000, 20000, 50000, 100000]
    hist = Counter()
    for n in char_counts:
        for b in buckets[1:]:
            if n < b:
                hist[b] += 1
                break
        else:
            hist[">100k"] += 1

    print("=" * 50)
    print("CHARACTER COUNT STATISTICS")
    print("=" * 50)
    print(f"  Total sections : {len(char_counts):,}")
    print(f"  Total characters: {total_chars:,}")
    print(f"  Min            : {min_len:,}")
    print(f"  Max            : {max_len:,}")
    print(f"  Mean           : {mean_len:,.1f}")
    print(f"  Median         : {median_len:,.1f}")
    print(f"  Std Dev        : {stdev_len:,.1f}")
    print()
    print(f"  Sections < 500 chars: {len(short_sections):,} ({len(short_sections)/len(char_counts)*100:.2f}%)")
    print(f"  Empty files         : {len(empty_files):,}")
    print()
    print("HISTOGRAM")
    print("-" * 50)
    for i in range(len(buckets) - 1):
        lo, hi = buckets[i], buckets[i + 1]
        count = hist.get(hi, 0)
        bar = "█" * max(1, int(count / max(1, len(char_counts)) * 50))
        print(f"  {lo:>6,} – {hi:>6,} : {count:>6,} {bar}")
    count = hist.get(">100k", 0)
    bar = "█" * max(1, int(count / max(1, len(char_counts)) * 50))
    print(f"  {'100k+':>15} : {count:>6,} {bar}")
    print()

    # Save short sections list
    if short_sections:
        report_path = os.path.join(input_dir, "short_sections_report.json")
        with open(report_path, "w", encoding="utf-8") as f:
            json.dump(
                [{"path": p, "chars": c} for p, c in short_sections],
                f, ensure_ascii=False, indent=2
            )
        print(f"Short sections list saved to: {report_path}")


def main():
    parser = argparse.ArgumentParser(description="Analyze cleaned section files")
    parser.add_argument("input_dir", help="Directory with cleaned section .txt files")
    args = parser.parse_args()
    analyze(args.input_dir)


if __name__ == "__main__":
    main()
