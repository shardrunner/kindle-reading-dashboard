#!/usr/bin/env python3
"""
export_xray.py - Export X-Ray characters, topics, and occurrences from .sdr sidecars.

Scans Kindle documents folders for *.xray or *.asc files, extracts:
- Characters / People, descriptions, occurrence counts
- Topics / Terms, descriptions
- Chapters

Usage:
    python export_xray.py [DOCUMENTS_DIR]
Default: /mnt/us/documents or D:/documents
"""
import glob
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
SRC_DIR = os.path.join(ROOT, "src")
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

from kindle_reading_dashboard.xray import parse_xray


def main():
    docs_dir = sys.argv[1] if len(sys.argv) > 1 else "D:/documents"
    if not os.path.isdir(docs_dir):
        # fallback to cached documents
        cached_docs = os.path.join(ROOT, "reader-dashboard", "cache", "documents")
        if os.path.isdir(cached_docs):
            docs_dir = cached_docs

    print(f"Scanning for X-Ray files in {docs_dir}...")
    xray_files = glob.glob(os.path.join(docs_dir, "**", "*.xray"), recursive=True) + \
                 glob.glob(os.path.join(docs_dir, "**", "*.asc"), recursive=True)

    if not xray_files:
        print("No .xray or .asc files found.")
        return

    print(f"Found {len(xray_files)} X-Ray file(s):\n")
    all_books_xray = {}

    for xf in xray_files:
        book_name = os.path.basename(os.path.dirname(xf)).replace(".sdr", "")
        parsed = parse_xray(xf)
        if parsed["characters"] or parsed["topics"]:
            all_books_xray[book_name] = parsed
            print(f"Book: {book_name}")
            print(f"  Characters ({len(parsed['characters'])}): {', '.join(c['name'] for c in parsed['characters'][:5])}{'...' if len(parsed['characters']) > 5 else ''}")
            print(f"  Topics ({len(parsed['topics'])}):     {', '.join(t['name'] for t in parsed['topics'][:5])}{'...' if len(parsed['topics']) > 5 else ''}")
            print(f"  Occurrences: {parsed['stats']['total_occurrences']}\n")

    out_json = os.path.join(HERE, "xray_summary.json")
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump(all_books_xray, f, ensure_ascii=False, indent=2)

    print(f"Wrote summary to {out_json}")


if __name__ == "__main__":
    main()
