# Calibre Plugin Migration Handoff

This document provides complete instructions and architecture specifications for an incoming agent to migrate/extend the **Calibre Plugin** (`calibre-plugin/`) to support the new metadata extracted by `kindle-reading-dashboard`.

---

## 1. Objective

Extend the Calibre plugin so users can optionally import the newly extracted Kindle metadata into Calibre custom columns (and optionally Calibre's native annotation database):

1. **Vocabulary Lookups Count** (`#kvocab`, int)
2. **Clippings Count** (`#kclippings`, int)
3. **Pace Consistency / Std Dev** (`#kwpmstddev`, int)
4. **Book Origin / Loan Type** (`#korigin`, text — e.g. "Purchased", "Kindle Unlimited", "Sideloaded")
5. **Goodreads Rating** (`#kgoodreads`, float)
6. *(Optional)* **Calibre Native Annotation Sync** (`db.set_annotations_for_book`)

---

## 2. Plugin Architecture & File Structure

The plugin is located in `calibre-plugin/` and is designed to run self-contained within Calibre (Python 3 / PyQt5 / PyQt6):

| File | Purpose |
|---|---|
| [`calibre-plugin/fields.py`](file:///home/michaelb/Documents/repos/external/kindle-reading-dashboard/calibre-plugin/fields.py) | **Single source of truth** for all importable columns (`FIELDS` list). |
| [`calibre-plugin/config.py`](file:///home/michaelb/Documents/repos/external/kindle-reading-dashboard/calibre-plugin/config.py) | Config dialog, persistent preferences (`JSONConfig`), and `Create missing columns…` helper. |
| [`calibre-plugin/engine.py`](file:///home/michaelb/Documents/repos/external/kindle-reading-dashboard/calibre-plugin/engine.py) | Data layer: performs USB/SSH syncing, decodes sidecars/databases, builds per-book dictionaries. |
| [`calibre-plugin/ui.py`](file:///home/michaelb/Documents/repos/external/kindle-reading-dashboard/calibre-plugin/ui.py) | GUI action, background `ThreadedJob`, and `_write_columns()` (matches books by ASIN/title and writes to `db.set_field`). |
| [`calibre-plugin/build.py`](file:///home/michaelb/Documents/repos/external/kindle-reading-dashboard/calibre-plugin/build.py) | Packaging script: zips the plugin into `kindle_reading_dashboard.zip`. |

---

## 3. Step-by-Step Migration Instructions

### Step 1: Update `calibre-plugin/fields.py`

Add the new candidate fields to `FIELDS`:

```python
# key, label, calibre datatype, default lookup name, on-by-default
FIELDS = [
    ("hours",            "Reading hours",               "float",    "#kreadtime",    True),
    ("minutes",          "Reading minutes",             "int",      "#kreadmin",     False),
    ("wpm",              "Reading pace (WPM)",          "int",      "#kwpm",         True),
    ("wpm_overall",      "WPM incl. breaks",            "int",      "#kwpmall",      False),
    ("wpm_std_dev",      "Pace std dev (consistency)",  "int",      "#kwpmstddev",   False),
    ("progress",         "Progress %",                  "int",      "#kprogress",    True),
    ("page",             "Furthest page",               "text",     "#kpage",        True),
    ("words",            "Words read",                  "int",      "#kwords",       True),
    ("book_words",       "Words in book",               "int",      "#kbookwords",   False),
    ("annotations",      "Highlights / notes (sidecar)","int",      "#kannots",      False),
    ("clippings",        "Clippings count (log)",       "int",      "#kclippings",   False),
    ("vocab_count",      "Vocabulary lookups",          "int",      "#kvocab",       False),
    ("origin",           "Book origin / type",          "text",     "#korigin",      False),
    ("goodreads",        "Goodreads rating",            "float",    "#kgoodreads",   False),
    ("status",           "Read status",                 "text",     "#kreadstatus",  True),
    ("last_read",        "Last read",                   "datetime", "#klastread",    False),
]
```

---

### Step 2: Update `calibre-plugin/engine.py`

1. **Include Extra Sidecar Extensions:**
   ```python
   EXTRA_SIDECAR_EXTS = (".ea", ".eal", ".xray", ".asc", ".phl")
   SIDECAR_EXTS = METRICS_EXTS + READER_EXTS + EXTRA_SIDECAR_EXTS
   ```

2. **Sync `vocab.db`, `My Clippings.txt`, and `.ea`:**
   * In `sync_ssh(cache, cfg, progress)`:
     * Pull `/mnt/us/system/vocabulary/vocab.db` -> `cache/vocab.db` (best-effort).
     * Pull `/mnt/us/documents/My Clippings.txt` -> `cache/documents/My Clippings.txt` (best-effort).
   * In `sync_usb(documents, cache, progress)`:
     * Copy `root/system/vocabulary/vocab.db` -> `cache/vocab.db`.
     * Copy `documents/My Clippings.txt` -> `cache/documents/My Clippings.txt`.

3. **Import or bundle helper parsers:**
   * Vocabulary: `load_vocabulary` from `kindle_reading_dashboard.vocab` or bundled parser function.
   * Clippings: `parse_clippings` from `kindle_reading_dashboard.clippings` or bundled parser function.
   * Speed Stats: Compute variance and standard deviation from `averageCalculator.normalDistributions`:
     ```python
     mean = sum_wpm / count
     variance = max(0.0, (sum_sq / count) - (mean ** 2))
     std_dev = round(math.sqrt(variance))
     ```
   * Origin mapping:
     ```python
     def _origin_label(origin_type):
         if origin_type == 21: return "Kindle Unlimited"
         if origin_type == 0: return "Purchased"
         return "Sideloaded" if origin_type is None else f"Type {origin_type}"
     ```

4. **Populate per-book records in `build_from_ccdb` & `build_from_usb`:**
   In `_book_from_sidecars(...)`, ensure the returned dictionary contains:
   ```python
   {
       "hours": ...,
       "minutes": ...,
       "wpm": stats.get("wpm_reading"),
       "wpm_overall": stats.get("wpm_overall"),
       "wpm_std_dev": stats.get("wpm_std_dev"),
       "progress": ...,
       "page": ...,
       "words": ...,
       "book_words": ...,
       "annotations": _annotations_count(azw3r),
       "clippings": len(book_clippings) or None,
       "vocab_count": len(book_vocab) or None,
       "origin": _origin_label(origin_type),
       "goodreads": goodreads_rating,
       "status": read_status,
       "last_read": ...,
       "has_data": ...
   }
   ```

---

### Step 3: Packaging & Build Verification

1. Run the build script to generate the distributable plugin zip:
   ```bash
   cd calibre-plugin
   python build.py
   ```
2. Test installation in Calibre:
   ```bash
   calibre-customize -a kindle_reading_dashboard.zip
   ```
3. Verify that opening **Calibre → Preferences → Plugins → Kindle Reading Dashboard → Configure**:
   * Shows the new checkboxes and custom column mapping rows.
   * `Create missing columns…` correctly creates `#kvocab`, `#kclippings`, `#kwpmstddev`, `#korigin`, `#kgoodreads`.

---

### Step 4: (Optional) Calibre Native Annotations Viewer Sync

If syncing quotes into Calibre's native Annotation database:
* Calibre's database API exposes `db.set_annotations_for_book(book_id, fmt, user_type, annot_list)` (Calibre 5.0+).
* Formatted highlight object structure in Calibre:
  ```python
  {
      "type": "highlight",
      "highlighted_text": quote_text,
      "notes": user_note,
      "timestamp": iso_timestamp,
      "pos_type": "epubcfi" # or generic position string
  }
  ```

---

## 4. Key Reference Files

* [`src/kindle_reading_dashboard/vocab.py`](file:///home/michaelb/Documents/repos/external/kindle-reading-dashboard/src/kindle_reading_dashboard/vocab.py) — Working reference for `vocab.db` SQLite schema.
* [`src/kindle_reading_dashboard/clippings.py`](file:///home/michaelb/Documents/repos/external/kindle-reading-dashboard/src/kindle_reading_dashboard/clippings.py) — Working reference for `My Clippings.txt` parsing.
* [`src/kindle_reading_dashboard/timer_stats.py`](file:///home/michaelb/Documents/repos/external/kindle-reading-dashboard/src/kindle_reading_dashboard/timer_stats.py) — Working reference for speed standard deviation calculations.
* [`docs/ai/extracted-metadata.md`](file:///home/michaelb/Documents/repos/external/kindle-reading-dashboard/docs/ai/extracted-metadata.md) — Full specification of all extracted data fields.
