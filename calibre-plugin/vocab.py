"""Vocabulary Builder database parser for Kindle (vocab.db).

Extracts dictionary lookups, words, stems, context sentences, and learning status.
"""
import os
import sqlite3
from typing import Any, Dict, List, Optional


def load_vocabulary(db_path: str) -> Dict[str, Any]:
    """Parse a Kindle vocab.db file and return structured vocabulary and lookup data."""
    if not db_path or not os.path.exists(db_path):
        return {
            "stats": {"total_words": 0, "total_lookups": 0, "mastered_words": 0, "learning_words": 0},
            "words": [],
            "by_book": {},
            "by_title": {},
        }

    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row
    cur = con.cursor()

    # Query books for metadata mapping
    books = {}
    try:
        for r in cur.execute("SELECT * FROM BOOK_INFO"):
            books[r["id"]] = {
                "id": r["id"],
                "asin": r["asin"] if "asin" in r.keys() else None,
                "guid": r["guid"] if "guid" in r.keys() else None,
                "lang": r["lang"] if "lang" in r.keys() else None,
                "title": r["title"] if "title" in r.keys() else None,
                "authors": r["authors"] if "authors" in r.keys() else None,
            }
    except sqlite3.Error:
        pass

    # Query dictionaries
    dicts = {}
    try:
        for r in cur.execute("SELECT * FROM DICTS"):
            dicts[r["id"]] = {
                "id": r["id"],
                "asin": r["asin"] if "asin" in r.keys() else None,
                "langin": r["langin"] if "langin" in r.keys() else None,
                "langout": r["langout"] if "langout" in r.keys() else None,
            }
    except sqlite3.Error:
        pass

    # Query lookups grouped by word_key
    lookups_by_word: Dict[str, List[Dict[str, Any]]] = {}
    lookups_by_book: Dict[str, List[Dict[str, Any]]] = {}
    lookups_by_title: Dict[str, List[Dict[str, Any]]] = {}
    total_lookups = 0

    try:
        for r in cur.execute("SELECT * FROM LOOKUPS ORDER BY timestamp ASC"):
            b_info = books.get(r["book_key"], {})
            lookup_item = {
                "id": r["id"],
                "word_key": r["word_key"],
                "book_key": r["book_key"],
                "book_asin": b_info.get("asin"),
                "book_title": b_info.get("title"),
                "dict_key": r["dict_key"] if "dict_key" in r.keys() else None,
                "pos": r["pos"] if "pos" in r.keys() else None,
                "usage": ((r["usage"] or "").strip()) if "usage" in r.keys() else "",
                "timestamp": r["timestamp"],
            }
            lookups_by_word.setdefault(r["word_key"], []).append(lookup_item)

            # Map by book ID / ASIN / GUID
            book_asin = b_info.get("asin")
            book_guid = b_info.get("guid")
            if book_asin:
                lookups_by_book.setdefault(book_asin, []).append(lookup_item)
            if book_guid and book_guid != book_asin:
                lookups_by_book.setdefault(book_guid, []).append(lookup_item)
            if r["book_key"] and r["book_key"] not in (book_asin, book_guid):
                lookups_by_book.setdefault(r["book_key"], []).append(lookup_item)

            b_title = b_info.get("title")
            if b_title:
                norm_title = "".join(ch for ch in b_title.lower() if ch.isalnum())
                if norm_title:
                    lookups_by_title.setdefault(norm_title, []).append(lookup_item)

            total_lookups += 1
    except sqlite3.Error:
        pass

    # Query words
    words_list: List[Dict[str, Any]] = []
    mastered = 0
    learning = 0

    try:
        for r in cur.execute("SELECT * FROM WORDS ORDER BY timestamp DESC"):
            cat = r["category"] if ("category" in r.keys() and r["category"] is not None) else 0
            is_mastered = (cat >= 100)
            if is_mastered:
                mastered += 1
            else:
                learning += 1

            w_lookups = lookups_by_word.get(r["word_key"], [])
            words_list.append({
                "id": r["id"],
                "word_key": r["word_key"],
                "word": r["word"],
                "stem": r["stem"] if "stem" in r.keys() else r["word"],
                "category": cat,
                "status": "mastered" if is_mastered else "learning",
                "timestamp": r["timestamp"],
                "lookup_count": len(w_lookups),
                "lookups": w_lookups,
            })
    except sqlite3.Error:
        pass

    con.close()

    return {
        "stats": {
            "total_words": len(words_list),
            "total_lookups": total_lookups,
            "mastered_words": mastered,
            "learning_words": learning,
        },
        "words": words_list,
        "by_book": lookups_by_book,
        "by_title": lookups_by_title,
    }
