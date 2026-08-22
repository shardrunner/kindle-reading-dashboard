#!/usr/bin/env python3
"""
export_vocab.py - Export Vocabulary Builder words and dictionary lookups to CSV.

Reads vocab.db (from a Kindle mounted as a drive or cached) and extracts:
- All words, stems, status (learning/mastered), lookup timestamps, and context sentences (usage)
- Exports vocabulary_lookups.csv and prints a summary.

Usage:
    python export_vocab.py [PATH_TO_VOCAB_DB_OR_KINDLE_ROOT]
Default: /mnt/us/system/vocabulary/vocab.db or D:/system/vocabulary/vocab.db
"""
import csv
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
SRC_DIR = os.path.join(ROOT, "src")
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

from kindle_reading_dashboard.vocab import load_vocabulary


def find_vocab_db(target):
    if os.path.isfile(target):
        return target
    candidates = [
        os.path.join(target, "system", "vocabulary", "vocab.db"),
        os.path.join(target, "vocabulary", "vocab.db"),
        os.path.join(target, "vocab.db"),
        os.path.join(ROOT, "reader-dashboard", "cache", "vocab.db"),
    ]
    for c in candidates:
        if os.path.isfile(c):
            return c
    return None


def main():
    target = sys.argv[1] if len(sys.argv) > 1 else "D:/"
    db_path = find_vocab_db(target)

    if not db_path:
        sys.exit(f"vocab.db not found at {target}. Specify a path to vocab.db or your Kindle drive root.")

    print(f"Loading vocabulary from {db_path}...")
    data = load_vocabulary(db_path)
    stats = data["stats"]

    print(f"Total unique words: {stats['total_words']}")
    print(f"Total lookups:      {stats['total_lookups']}")
    print(f"Mastered words:     {stats['mastered_words']}")
    print(f"Learning words:     {stats['learning_words']}\n")

    rows = []
    for w in data["words"]:
        if w["lookups"]:
            for lk in w["lookups"]:
                rows.append({
                    "word": w["word"],
                    "stem": w["stem"],
                    "status": w["status"],
                    "book_title": lk.get("book_title") or "",
                    "book_asin": lk.get("book_asin") or "",
                    "timestamp": lk.get("timestamp") or "",
                    "usage_context": lk.get("usage") or "",
                })
        else:
            rows.append({
                "word": w["word"],
                "stem": w["stem"],
                "status": w["status"],
                "book_title": "",
                "book_asin": "",
                "timestamp": w.get("timestamp") or "",
                "usage_context": "",
            })

    out_csv = os.path.join(HERE, "vocabulary_lookups.csv")
    with open(out_csv, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=["word", "stem", "status", "book_title", "book_asin", "timestamp", "usage_context"])
        writer.writeheader()
        writer.writerows(rows)

    print(f"Wrote {len(rows)} entries to {out_csv}")


if __name__ == "__main__":
    main()
