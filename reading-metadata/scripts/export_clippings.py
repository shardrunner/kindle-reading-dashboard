#!/usr/bin/env python3
"""
export_clippings.py - Export My Clippings.txt highlights, notes, and bookmarks to CSV.

Reads My Clippings.txt (from a Kindle mounted as a drive or cached) and extracts:
- Book title, author, type (highlight/note/bookmark), page, location, date, and text
- Exports clippings.csv and prints a summary.

Usage:
    python export_clippings.py [PATH_TO_CLIPPINGS_OR_KINDLE_ROOT]
Default: /mnt/us/documents/My Clippings.txt or D:/documents/My Clippings.txt
"""
import csv
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
SRC_DIR = os.path.join(ROOT, "src")
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

from kindle_reading_dashboard.clippings import parse_clippings


def find_clippings_file(target):
    if os.path.isfile(target):
        return target
    candidates = [
        os.path.join(target, "documents", "My Clippings.txt"),
        os.path.join(target, "My Clippings.txt"),
        os.path.join(ROOT, "reader-dashboard", "cache", "documents", "My Clippings.txt"),
    ]
    for c in candidates:
        if os.path.isfile(c):
            return c
    return None


def main():
    target = sys.argv[1] if len(sys.argv) > 1 else "D:/documents"
    clip_path = find_clippings_file(target)

    if not clip_path:
        sys.exit(f"My Clippings.txt not found at {target}. Specify a path to My Clippings.txt or your Kindle documents folder.")

    print(f"Loading clippings from {clip_path}...")
    data = parse_clippings(clip_path)
    stats = data["stats"]

    print(f"Total clippings: {stats['total_clippings']}")
    print(f"Highlights:      {stats['highlights']}")
    print(f"Notes:           {stats['notes']}")
    print(f"Bookmarks:       {stats['bookmarks']}\n")

    out_csv = os.path.join(HERE, "clippings.csv")
    with open(out_csv, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=["title", "author", "type", "page", "location", "added_at", "text"])
        writer.writeheader()
        writer.writerows(data["clippings"])

    print(f"Wrote {len(data['clippings'])} entries to {out_csv}")


if __name__ == "__main__":
    main()
