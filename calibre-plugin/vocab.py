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
        for row in cur.execute("SELECT * FROM BOOK_INFO"):
            r = dict(row)
            bid = r.get("id")
            if bid:
                books[bid] = {
                    "id": bid,
                    "asin": r.get("asin"),
                    "guid": r.get("guid"),
                    "lang": r.get("lang"),
                    "title": r.get("title"),
                    "authors": r.get("authors"),
                }
    except sqlite3.Error:
        pass

    # Query dictionaries
    dicts = {}
    try:
        for tname in ("DICT_INFO", "DICTS"):
            try:
                for row in cur.execute(f"SELECT * FROM {tname}"):
                    r = dict(row)
                    did = r.get("id")
                    if did:
                        dicts[did] = {
                            "id": did,
                            "asin": r.get("asin"),
                            "langin": r.get("langin"),
                            "langout": r.get("langout"),
                        }
                break
            except sqlite3.Error:
                continue
    except sqlite3.Error:
        pass

    # Query lookups grouped by word_key
    lookups_by_word: Dict[str, List[Dict[str, Any]]] = {}
    lookups_by_book: Dict[str, List[Dict[str, Any]]] = {}
    lookups_by_title: Dict[str, List[Dict[str, Any]]] = {}
    total_lookups = 0

    try:
        for row in cur.execute("SELECT * FROM LOOKUPS ORDER BY timestamp ASC"):
            r = dict(row)
            word_key = r.get("word_key") or r.get("id")
            book_key = r.get("book_key")
            b_info = books.get(book_key, {}) if book_key else {}
            lookup_item = {
                "id": r.get("id"),
                "word_key": word_key,
                "book_key": book_key,
                "book_asin": b_info.get("asin"),
                "book_title": b_info.get("title"),
                "dict_key": r.get("dict_key"),
                "pos": r.get("pos"),
                "usage": (r.get("usage") or "").strip(),
                "timestamp": r.get("timestamp"),
            }
            if word_key:
                lookups_by_word.setdefault(word_key, []).append(lookup_item)

            # Map by book ID / ASIN / GUID
            book_asin = b_info.get("asin")
            book_guid = b_info.get("guid")
            if book_asin:
                lookups_by_book.setdefault(book_asin, []).append(lookup_item)
            if book_guid and book_guid != book_asin:
                lookups_by_book.setdefault(book_guid, []).append(lookup_item)
            if book_key and book_key not in (book_asin, book_guid):
                lookups_by_book.setdefault(book_key, []).append(lookup_item)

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
        for row in cur.execute("SELECT * FROM WORDS ORDER BY timestamp DESC"):
            r = dict(row)
            word_key = r.get("id") or r.get("word_key")
            cat = r.get("category") or 0
            is_mastered = (cat >= 100)
            if is_mastered:
                mastered += 1
            else:
                learning += 1

            w_lookups = lookups_by_word.get(word_key, []) if word_key else []
            words_list.append({
                "id": r.get("id"),
                "word_key": word_key,
                "word": r.get("word") or "",
                "stem": r.get("stem") or r.get("word") or "",
                "category": cat,
                "status": "mastered" if is_mastered else "learning",
                "timestamp": r.get("timestamp"),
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
        "books": books,
        "by_book": lookups_by_book,
        "by_title": lookups_by_title,
    }

