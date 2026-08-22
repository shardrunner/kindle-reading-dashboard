"""Parser for Kindle 'My Clippings.txt' files.

Extracts highlights, notes, bookmarks, timestamps, locations, and book details.
"""
import os
import re
from typing import Any, Dict, List, Optional

_HEADER_RE = re.compile(r"^(.*?)(?:\s*\(([^()]+)\))?\s*$")
_PAGE_RE = re.compile(r"(?:page|seite|p[áa]g(?:ina)?|p\.)\s*(\d+)", re.IGNORECASE)
_LOC_RE = re.compile(r"(?:location|position|emplacement|posici[óo]n)\s*([0-9]+(?:-[0-9]+)?)", re.IGNORECASE)
_DATE_RE = re.compile(r"(?:added on|hinzugef[üu]gt am|ajout[ée] le|a[ñn]adido el)\s+(.*)$", re.IGNORECASE)


def _parse_entry_type(meta_line: str) -> str:
    line_lower = meta_line.lower()
    if any(k in line_lower for k in ("note", "notiz", "nota")):
        return "note"
    if any(k in line_lower for k in ("bookmark", "lesezeichen", "signet", "marcador", "segnalibro")):
        return "bookmark"
    return "highlight"


def parse_clippings(content_or_path: str) -> Dict[str, Any]:
    """Parse Kindle My Clippings.txt content or file path into structured records."""
    if os.path.exists(content_or_path):
        try:
            with open(content_or_path, "r", encoding="utf-8-sig", errors="replace") as f:
                raw_text = f.read()
        except OSError:
            raw_text = ""
    else:
        raw_text = content_or_path

    entries = raw_text.split("==========")
    clippings_list: List[Dict[str, Any]] = []
    by_title: Dict[str, List[Dict[str, Any]]] = {}

    type_counts = {"highlight": 0, "note": 0, "bookmark": 0}

    for block in entries:
        lines = [line.strip() for line in block.strip().splitlines() if line.strip()]
        if len(lines) < 2:
            continue

        title_line = lines[0]
        meta_line = lines[1]
        body = "\n".join(lines[2:]).strip() if len(lines) > 2 else ""

        # Extract title and author
        title = title_line
        author = ""
        m_head = _HEADER_RE.match(title_line)
        if m_head:
            title = m_head.group(1).strip()
            author = (m_head.group(2) or "").strip()

        # Extract metadata
        entry_type = _parse_entry_type(meta_line)
        type_counts[entry_type] = type_counts.get(entry_type, 0) + 1

        page: Optional[int] = None
        m_page = _PAGE_RE.search(meta_line)
        if m_page:
            try:
                page = int(m_page.group(1))
            except ValueError:
                pass

        location: Optional[str] = None
        m_loc = _LOC_RE.search(meta_line)
        if m_loc:
            location = m_loc.group(1)

        added_at: Optional[str] = None
        m_date = _DATE_RE.search(meta_line)
        if m_date:
            added_at = m_date.group(1).strip()

        clipping_record = {
            "title": title,
            "author": author,
            "type": entry_type,
            "page": page,
            "location": location,
            "added_at": added_at,
            "text": body,
        }
        clippings_list.append(clipping_record)

        # Normalize title for grouping
        norm_title = "".join(ch for ch in title.lower() if ch.isalnum())
        if norm_title:
            by_title.setdefault(norm_title, []).append(clipping_record)

    return {
        "stats": {
            "total_clippings": len(clippings_list),
            "highlights": type_counts["highlight"],
            "notes": type_counts["note"],
            "bookmarks": type_counts["bookmark"],
        },
        "clippings": clippings_list,
        "by_title": by_title,
    }


def _extract_clipping_blocks(text: str) -> List[tuple]:
    """Split text into raw entry blocks with deduplication keys."""
    raw_blocks = text.split("==========")
    blocks = []
    for block in raw_blocks:
        lines = [line.strip() for line in block.strip().splitlines() if line.strip()]
        if len(lines) < 2:
            continue
        title_line = lines[0]
        meta_line = lines[1]
        body = "\n".join(lines[2:]).strip() if len(lines) > 2 else ""
        key = (title_line, meta_line, body)
        blocks.append((key, block.strip()))
    return blocks


def merge_clippings_text(existing_text: str, incoming_text: str) -> str:
    """Merge existing and incoming clippings text, preserving all older entries and appending new ones."""
    if not existing_text or not existing_text.strip():
        return incoming_text or ""
    if not incoming_text or not incoming_text.strip():
        return existing_text

    existing_blocks = _extract_clipping_blocks(existing_text)
    if not existing_blocks:
        return incoming_text

    incoming_blocks = _extract_clipping_blocks(incoming_text)
    if not incoming_blocks:
        return existing_text

    seen_keys = {key for key, _ in existing_blocks}
    new_raw = [raw for key, raw in incoming_blocks if key not in seen_keys]

    if not new_raw:
        return existing_text

    all_raw = [raw for _, raw in existing_blocks] + new_raw
    return "\n==========\n".join(all_raw) + "\n==========\n"


def merge_clippings_bytes(existing_bytes: bytes, incoming_bytes: bytes) -> bytes:
    """Merge existing and incoming clippings byte strings, returning UTF-8 with BOM bytes."""
    existing_text = existing_bytes.decode("utf-8-sig", errors="replace") if existing_bytes else ""
    incoming_text = incoming_bytes.decode("utf-8-sig", errors="replace") if incoming_bytes else ""
    merged_text = merge_clippings_text(existing_text, incoming_text)
    if not merged_text.startswith("\ufeff"):
        merged_text = "\ufeff" + merged_text
    return merged_text.encode("utf-8")

