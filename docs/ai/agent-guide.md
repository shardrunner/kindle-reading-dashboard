# Agent Guide: Changes & New Capabilities in `kindle-reading-dashboard`

This guide briefs an incoming AI agent on the architecture, the extended extraction pipeline, new files and data sources, the updated cache layout, and how to query the machine-readable dataset.

---

## 1. What Changed (Executive Summary)
Previously, the toolkit only extracted **`cc.db`** (basic catalog/series), **`fmcache.db`** (Mark as Read status), and **KRDS sidecars** (`timer.model` reading time and `.azw3r` bare annotation offsets).

The extraction pipeline now captures **all reading metadata and assets on the Kindle**:
1. **Vocabulary Builder** (`vocab.db`) — Dictionary lookups with exact context sentences.
2. **Universal Clippings** (`My Clippings.txt`) — Full plaintext quotes for all book formats (KFX, MOBI, AZW3, DRM).
3. **Cover Thumbnails** (`/system/thumbnails/`) — Synced and served statically at `/thumbnails/`.
4. **X-Ray & Social Sidecars** (`.xray`, `.asc`, `.phl`, `.ea`) — Characters, topics, occurrence spans, community highlights, and Goodreads ratings.
5. **Deeper KRDS Stats** — Reading speed variance (`wpm_variance`), standard deviation (`wpm_std_dev`), outlier samples, and dictionary overrides.
6. **Detailed App Telemetry** — Timestamped book open, close (with duration), and completion events.

---

## 2. Updated Cache & Directory Layout

During `sync` (SSH or USB), all raw files are mirrored locally under `reader-dashboard/cache/`:

```
reader-dashboard/cache/
├── archive.json                           # Persistent cumulative archive (never loses deleted books)
├── cc.db                                  # Content Catalog SQLite database
├── fmcache.db                             # Fast-metrics telemetry & read states
├── vocab.db                               # Vocabulary Builder SQLite database
├── thumbnails/                            # Book cover thumbnail images (*.jpg)
│   └── thumbnail_<ASIN>_EBOK_portrait.jpg
└── documents/
    ├── My Clippings.txt                   # Raw universal highlights & notes
    └── <Author>/
        └── <Book>.sdr/                    # Per-book sidecars
            ├── *.azw3f / *.yjf / *.mbs    # Reading timer models
            ├── *.azw3r / *.yjr / *.mbp1   # Annotation caches & display preferences
            ├── *.xray / *.asc             # X-Ray character & topic databases
            ├── *.phl                      # Popular community highlights
            └── *.ea / *.eal               # End Actions & Goodreads ratings
```

---

## 3. Extraction Modules (`src/kindle_reading_dashboard/`)

Modular parsers live in `src/` (configured in `pyproject.toml`):

* `vocab.py` -> `load_vocabulary(db_path)`: Parses `WORDS`, `LOOKUPS`, `BOOK_INFO`, `DICTS`. Returns global stats, word lists, and a `by_book` lookup map.
* `clippings.py` -> `parse_clippings(file_or_text)`: Multi-lingual parser for `My Clippings.txt`. Returns parsed highlights, notes, bookmarks, and a `by_title` map.
* `xray.py` -> `parse_xray(path)`, `parse_phl(path)`, `parse_end_actions(path)`: Handles SQLite/JSON X-Ray sidecars, popular highlights, and Goodreads metadata.
* `timer_stats.py` -> `compute_timer_stats(tm, bi)`: Calculates WPM variance, standard deviation, and outlier lists from `timer.model`.
* `telemetry.py` -> `parse_fmcache_telemetry(db_path)`: Groups `ereader_open_book`, `ereader_close_book`, and `eink_end_actions_class_instance` records by ASIN.

---

## 4. Querying `library.json`

The consolidated output lives at `reader-dashboard/web/library.json`:

* **Top-Level Keys:**
  * `d["totals"]`: Includes `vocabulary_words`, `vocabulary_lookups`, `clippings_count`.
  * `d["vocabulary"]`: Full global vocabulary dataset `{ stats, words }`.
  * `d["clippings"]`: Full global clippings log `{ stats, clippings }`.
  * `d["telemetry"]`: Account-wide aggregate telemetry `{ aggregate, total_books_with_events }`.
  * `d["books"]`: List of enriched book objects.
* **Per-Book Fields (`b in d["books"]`):**
  * `b["thumbnail"]`: e.g. `"thumbnails/thumbnail_B088H7KLCG_EBOK_portrait.jpg"`.
  * `b["vocabulary"]`: Array of lookups made while reading this book (with context sentences).
  * `b["clippings"]`: Array of clippings from `My Clippings.txt` matching this book.
  * `b["xray"]`: `{ characters, topics, chapters, stats }`.
  * `b["popular_highlights"]`: `[{ start, end, highlight_count }]`.
  * `b["end_actions"]`: Goodreads rating, reviews, recommendations, author bio.
  * `b["telemetry"]`: `{ open_events, close_events, completion_events }`.
  * `b["stats"]`: Includes `wpm_variance`, `wpm_std_dev`, `outliers_count`, `outliers`.
  * `b["publicationDate"]`, `b["addedDate"]`, `b["originType"]`, `b["isDRMProtected"]`, `b["dictionary_override"]`.

---

## 5. CLI Scripts & Testing

* **CLI Export Tools (`reading-metadata/scripts/`):**
  * `python export_vocab.py [PATH]` -> `vocabulary_lookups.csv`
  * `python export_clippings.py [PATH]` -> `clippings.csv`
  * `python export_xray.py [DOCS_DIR]` -> `xray_summary.json`
* **Test Suite:**
  * Run with `uv run pytest` (`tests/test_extractors.py`, `tests/test_integration.py`).
* **Schema Documentation:**
  * Detailed schema specification is maintained in `docs/ai/extracted-metadata.md`.
