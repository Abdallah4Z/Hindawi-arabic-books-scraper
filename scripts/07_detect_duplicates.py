#!/usr/bin/env python3
"""
Fast cross-book near-duplicate section detector (multiprocessed).

Uses a simplified MinHash + LSH approach optimized for the >95% threshold.
Splits work across all CPU cores.

Usage:
  python 07_detect_duplicates.py /path/to/cleaned_sections [--remove]
"""

import argparse
import hashlib
import json
import os
import time
from collections import defaultdict
from difflib import SequenceMatcher
from multiprocessing import Pool, cpu_count
from pathlib import Path

SIM_THRESHOLD = 0.95
SAMPLE_LEN = 4000
NUM_PERM = 64       # Reduced from 128 for speed
BANDS = 8
ROWS = 8            # 8 × 8 = 64


def _hash_str(s: str) -> int:
    return int(hashlib.md5(s.encode("utf-8")).hexdigest(), 16)


def get_sample_shingles(text: str, k: int = 4, max_shingles: int = 2000):
    """
    Return word k-shingles, sampled to a max count for speed.
    For very long texts this keeps MinHash computation fast.
    """
    words = text.split()
    if len(words) < k:
        return [" ".join(words)]
    shingles = [" ".join(words[i : i + k]) for i in range(len(words) - k + 1)]
    # If too many shingles, sample evenly
    if len(shingles) > max_shingles:
        step = len(shingles) // max_shingles
        shingles = shingles[::step][:max_shingles]
    return shingles


def compute_minhash_for_record(args):
    """Worker: compute MinHash + metadata for one record."""
    idx, rel_path, text = args
    shingles = get_sample_shingles(text)
    # Simple MinHash with multiplicative hashing
    p = (1 << 61) - 1
    # Pre-seeded constants (deterministic)
    seeds_a = [16777619, 2147483647, 48271, 69621, 22695477, 1103515245,
               134775813, 25214903917, 281, 59, 53, 47, 43, 41, 37, 31,
               29, 23, 19, 17, 13, 11, 7, 5, 3, 2, 2147483629, 2147483587,
               2147483563, 2147483543, 2147483497, 2147483477,
               2147483647, 2147483629, 2147483587, 2147483563,
               2147483543, 2147483497, 2147483477, 2147483647,
               2147483629, 2147483587, 2147483563, 2147483543,
               2147483497, 2147483477, 2147483647, 2147483629,
               2147483587, 2147483563, 2147483543, 2147483497,
               2147483477, 2147483647, 2147483629, 2147483587,
               2147483563, 2147483543, 2147483497, 2147483477,
               2147483647, 2147483629, 2147483587, 2147483563][:NUM_PERM]
    seeds_b = [12345, 67890, 11111, 22222, 33333, 44444, 55555, 66666,
               77777, 88888, 99999, 10101, 12121, 13131, 14141, 15151,
               16161, 17171, 18181, 19191, 20202, 21212, 23232, 24242,
               25252, 26262, 27272, 28282, 29292, 30303, 31313, 32323,
               34343, 35353, 36363, 37373, 38383, 39393, 40404, 41414,
               43434, 44444, 45454, 46464, 47474, 48484, 49494, 50505,
               52525, 53535, 54545, 55555, 56565, 57575, 58585, 59595,
               60606, 61616, 63636, 64646, 65656, 66666, 67676, 68686][:NUM_PERM]

    hv = [p] * NUM_PERM
    for shingle in shingles:
        h = _hash_str(shingle)
        for i in range(NUM_PERM):
            val = (seeds_a[i] * h + seeds_b[i]) % p
            if val < hv[i]:
                hv[i] = val

    bands = [tuple(hv[i * ROWS : (i + 1) * ROWS]) for i in range(BANDS)]
    return {
        "idx": idx,
        "rel_path": rel_path,
        "text": text,
        "chars": len(text),
        "bands": bands,
    }


def fast_ratio(a: str, b: str) -> float:
    sa = a[:SAMPLE_LEN]
    sb = b[:SAMPLE_LEN]
    return SequenceMatcher(None, sa, sb, autojunk=False).ratio()


def full_ratio(a: str, b: str) -> float:
    return SequenceMatcher(None, a, b, autojunk=False).ratio()


def load_records(input_dir: str):
    records = []
    for dirpath, _, filenames in os.walk(input_dir):
        for fname in filenames:
            if not fname.endswith(".txt"):
                continue
            abs_path = os.path.join(dirpath, fname)
            rel_path = os.path.relpath(abs_path, input_dir)
            try:
                with open(abs_path, "r", encoding="utf-8") as f:
                    text = f.read()
            except Exception:
                continue
            records.append((len(records), rel_path, text))
    return records


def verify_pair(args):
    """Worker: verify a single candidate pair."""
    rec_a, rec_b, threshold = args
    # Length pre-filter
    len_a, len_b = rec_a["chars"], rec_b["chars"]
    if len_a == 0 or len_b == 0:
        return None
    if max(len_a, len_b) / min(len_a, len_b) > 2.0:
        return None
    # Fast sample check
    fr = fast_ratio(rec_a["text"], rec_b["text"])
    if fr < threshold:
        return None
    # Full check
    ratio = full_ratio(rec_a["text"], rec_b["text"])
    if ratio >= threshold:
        return {
            "section_a": rec_a["rel_path"],
            "section_b": rec_b["rel_path"],
            "similarity": round(ratio, 6),
            "chars_a": len_a,
            "chars_b": len_b,
        }
    return None


def find_duplicates(input_dir: str):
    print(f"Loading sections from {input_dir} ...")
    raw_records = load_records(input_dir)
    n = len(raw_records)
    print(f"Loaded {n:,} sections\n")

    if n < 2:
        print("Not enough sections to compare.")
        return [], []

    # Step 1: Compute MinHash in parallel
    print(f"Computing MinHash signatures ({NUM_PERM} perm) with {cpu_count()} workers ...")
    start = time.time()
    with Pool(processes=max(1, cpu_count() - 1)) as pool:
        records = pool.map(compute_minhash_for_record, raw_records)
    print(f"  Done in {time.time() - start:.1f}s\n")

    # Step 2: Build LSH index
    print("Building LSH index ...")
    start = time.time()
    lsh_table = defaultdict(list)
    for rec in records:
        for band_idx, band in enumerate(rec["bands"]):
            lsh_table[(band_idx, band)].append(rec)
    print(f"  Done in {time.time() - start:.1f}s\n")

    # Step 3: Collect candidate pairs
    print("Collecting candidate pairs ...")
    start = time.time()
    candidates = set()
    for bucket in lsh_table.values():
        if len(bucket) < 2:
            continue
        # Compare all pairs in this bucket
        for i in range(len(bucket)):
            for j in range(i + 1, len(bucket)):
                a_idx = bucket[i]["idx"]
                b_idx = bucket[j]["idx"]
                if a_idx > b_idx:
                    a_idx, b_idx = b_idx, a_idx
                candidates.add((a_idx, b_idx))
    print(f"  {len(candidates):,} candidate pairs in {time.time() - start:.1f}s\n")

    # Step 4: Verify candidates in parallel
    print(f"Verifying candidates (threshold = {SIM_THRESHOLD}) ...")
    start = time.time()
    verification_args = [
        (records[a], records[b], SIM_THRESHOLD)
        for a, b in candidates
    ]
    duplicates = []
    batch_size = max(1, len(verification_args) // (cpu_count() * 4))
    with Pool(processes=max(1, cpu_count() - 1)) as pool:
        for result in pool.imap_unordered(verify_pair, verification_args, chunksize=batch_size):
            if result is not None:
                duplicates.append(result)
    print(f"  {len(duplicates)} duplicates found in {time.time() - start:.1f}s\n")

    return duplicates, records


def remove_duplicates(input_dir: str, duplicates: list[dict], records: list[dict]):
    to_delete = set()
    for dup in duplicates:
        a = dup["section_a"]
        b = dup["section_b"]
        # Keep the longer one; if tie, keep lexicographically first
        len_a = next(r["chars"] for r in records if r["rel_path"] == a)
        len_b = next(r["chars"] for r in records if r["rel_path"] == b)
        if len_a >= len_b:
            to_delete.add(b)
        else:
            to_delete.add(a)

    print(f"Removing {len(to_delete)} duplicate sections ...")
    removed = 0
    for rel_path in to_delete:
        abs_path = os.path.join(input_dir, rel_path)
        if os.path.exists(abs_path):
            os.remove(abs_path)
            removed += 1
    print(f"  Removed {removed} files")

    # Update metadata
    meta_path = os.path.join(input_dir, "metadata.json")
    if os.path.exists(meta_path):
        with open(meta_path, "r", encoding="utf-8") as f:
            meta = json.load(f)
        for book in meta:
            book["sections"] = [s for s in book["sections"] if s["path"] not in to_delete]
            book["section_count"] = len(book["sections"])
        meta = [b for b in meta if b["section_count"] > 0]
        with open(meta_path, "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False, indent=2)
        print(f"  Updated metadata.json")

    # Remove empty dirs
    for dirpath, dirnames, filenames in os.walk(input_dir, topdown=False):
        if not dirnames and not filenames and dirpath != input_dir:
            try:
                os.rmdir(dirpath)
            except OSError:
                pass

    return removed


def main():
    parser = argparse.ArgumentParser(description="Fast duplicate section detector")
    parser.add_argument("input_dir", help="Directory with cleaned section .txt files")
    parser.add_argument("--remove", action="store_true", help="Remove duplicates")
    parser.add_argument("--report", default="duplicates_report.json", help="Report path")
    args = parser.parse_args()

    duplicates, records = find_duplicates(args.input_dir)

    print(f"{'='*50}")
    print("DUPLICATE DETECTION RESULTS")
    print(f"{'='*50}")
    print(f"  Total sections      : {len(records):,}")
    print(f"  Duplicate pairs     : {len(duplicates)}")
    if duplicates:
        sims = [d["similarity"] for d in duplicates]
        print(f"  Similarity range    : {min(sims):.4f} – {max(sims):.4f}")
        import statistics
        print(f"  Mean similarity     : {statistics.mean(sims):.4f}")

    report = {
        "total_sections": len(records),
        "duplicate_pairs": len(duplicates),
        "threshold": SIM_THRESHOLD,
        "duplicates": duplicates,
    }
    with open(args.report, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print(f"\nReport saved to {args.report}")

    if args.remove and duplicates:
        removed = remove_duplicates(args.input_dir, duplicates, records)
        print(f"\nAfter removal: {len(records) - removed} sections remain")


if __name__ == "__main__":
    main()
