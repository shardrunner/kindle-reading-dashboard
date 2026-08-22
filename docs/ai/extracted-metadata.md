# Extracted Metadata Reference & Machine-Readable Schema

This document details all metadata extracted from the Kindle filesystem, databases, and sidecars by `kindle-reading-dashboard`, along with the structure of `reader-dashboard/web/library.json`.

---

## 1. Top-Level `library.json` Schema

The build step generates a single, unified, machine-readable JSON structure at `reader-dashboard/web/library.json`:

```json
{
  "totals": {
    "books": 531,
    "on_device_books": 420,
    "archived_books": 111,
    "with_sidecar": 119,
    "hours": 477.1,
    "words": 5810409,
    "annotations": 1571,
    "read": 20,
    "reading": 0,
    "vocabulary_words": 142,
    "vocabulary_lookups": 215,
    "clippings_count": 89,
    "fm_aggregate": null,
    "avg_wpm": 203
  },

  "vocabulary": {
    "stats": {
      "total_words": 142,
      "total_lookups": 215,
      "mastered_words": 30,
      "learning_words": 112
    },
    "words": [ ... ]
  },
  "clippings": {
    "stats": {
      "total_clippings": 89,
      "highlights": 75,
      "notes": 10,
      "bookmarks": 4
    },
    "clippings": [ ... ]
  },
  "telemetry": {
    "aggregate": null,
    "total_books_with_events": 14
  },
  "books": [ ... ]
}
```

---

## 2. Per-Book Metadata Structure

Each object in the `books` array contains:

### Identity & Catalog Metadata (`cc.db` / `Entries`)
* `uuid` *(string)*: Unique record ID from `cc.db`.
* `title` *(string)*: Display title (`p_titles_0_nominal`).
* `author` *(string)*: Author name extracted from `j_credits` or `p_credits_0_name_collation`.
* `cdeKey` *(string)*: ASIN (store books) or UUID (sideloaded items).
* `cdeType` *(string)*: Content type (e.g., `EBOK`, `PDOC`).
* `guid` *(string | null)*: GUID identifier (`p_guid`).
* `publisher` *(string | null)*: Publisher name.
* `language` *(string | null)*: Primary book language (`p_languages_0`).
* `publicationDate` *(string | null)*: Original publication date (`p_publicationDate`).
* `addedDate` *(int | null)*: Device download/import timestamp in epoch seconds (`p_modificationTime`).
* `originType` *(int | null)*: Content origin code (`0` = direct/purchased, `21` = Kindle Unlimited / Prime).
* `isDRMProtected` *(bool)*: Boolean flag for DRM protection (`p_isDRMProtected`).
* `isIndexed` *(bool)*: Whether full-text search indexing is complete (`p_contentIndexedState`).
* `diskUsage` *(int | null)*: Actual disk space used in bytes (`p_diskUsage`).
* `contentSize` *(int | null)*: Uncompressed content size in bytes (`p_contentSize`).
* `watermark` *(string | null)*: Lending or DRM watermark tag (`p_watermark`).
* `mimeType` *(string | null)*: MIME type (e.g. `application/x-mobipocket-ebook`).
* `thumbnail` *(string | null)*: Relative path to cover thumbnail image (e.g. `thumbnails/thumbnail_B00..._EBOK_portrait.jpg`).
* `location` *(string | null)*: Content path on device (e.g. `/mnt/us/documents/...`).
* `isArchived` *(int | null)*: Amazon Cloud archive flag (`p_isArchived` from `cc.db`). `1` = Cloud archived item (stored in Amazon Cloud / no local flash file path), `0` = downloaded / local flash content, `null` = synthetic item / not present in `cc.db`.
* `on_device` *(bool)*: Physical device presence (`true` if book is currently on Kindle device in `cc.db`, `false` if deleted from device and preserved only in cumulative `archive.json` or synthesized from `vocab.db` / `My Clippings.txt`).
* `series` *(object | null)*: `{ label, name, seriesId }`.

### Reading Status & Reading State
* `percentFinished` *(float | null)*: Percent complete (0–100) from `cc.db`.
* `readState` *(int | null)*: Legacy state from `cc.db` (`0`=unread, `1`=reading, `2`=read).
* `read_status` *(string)*: Consolidated read state (`read`, `reading`, `abandoned`, `unread`), incorporating modern `fmcache` overrides and device presence.
* `fm_read_state` *(string | null)*: Modern Mark as Read value (`READ`, `UNREAD`, or `null`).
* `lastAccess` *(int | null)*: Last accessed epoch seconds from `cc.db`.

### Reading Timer Statistics (`stats` object from `timer.model` & `book.info.store`)
* `minutes` *(float)*: Total reading time in minutes (`totalTime / 60000`).
* `hours` *(float)*: Total reading time in hours (`minutes / 60`).
* `words_read` *(int)*: Cumulative words read during timed reading (`totalWords`).
* `percent_read` *(float)*: Percentage read according to word count (`totalPercent * 100`).
* `wpm_overall` *(int)*: Overall words per minute including pause intervals (`words_read / minutes`).
* `wpm_reading` *(int)*: Primary focused reading speed (Cluster 0 mean from `averageCalculator.normalDistributions[0]`).
* `wpm_variance` *(float)*: Reading pace variance of the primary reading cluster.
* `wpm_std_dev` *(float)*: Standard deviation of reading pace (consistency metric) of the primary reading cluster.
* `speed_samples` *(int)*: Number of speed samples captured in the primary reading cluster.
* `clusters` *(array)*: Gaussian Mixture Model breakdown for all detected activity modes:
  * `[{ cluster: 0, label: "Reading", count: 1418, wpm: 246, std_dev: 39.6 }, { cluster: 1, label: "Skimming", count: 4683, wpm: 570, std_dev: 719.35 }, { cluster: 2, label: "Page Turning", count: 1221, wpm: 5213, std_dev: 3262.03 }]`.
* `outliers_count` *(int)*: Count of discarded extreme samples (rapid skimming/page-turn events exceeding normal distributions).
* `outliers` *(float[])*: Speed values of discarded outliers (e.g. `[16415.1, 17635.8]`).
* `samples_recorded` *(int)*: Count of raw individual sample points in `samples1` and `samples2`.
* `book_words` *(int)*: Total word count in the book from `book.info.store`.

### Annotations & Reader Configuration
* `annotations` *(array)*: List of highlights, notes, and bookmarks with positions and timestamps (and assembled text when DRM-free AZW3 unpacking is enabled).
* `dictionary_override` *(string | null)*: Per-book dictionary path override from `.azw3r`/`.yjr` (`dictionary` key).

### Vocabulary Lookups (`vocabulary` array per book)
List of dictionary lookups made while reading this book (from `/mnt/us/system/vocabulary/vocab.db`):
* `id` *(string)*: Unique lookup ID.
* `word_key` *(string)*: Word identifier (e.g. `en:ephemeral`).
* `dict_key` *(string)*: Dictionary used.
* `pos` *(string)*: Character/location position where the word was clicked.
* `usage` *(string)*: The full sentence context containing the word.
* `timestamp` *(int)*: Lookup timestamp in milliseconds.

### Clippings (`clippings` array per book)
List of entries matched from `/mnt/us/documents/My Clippings.txt`:
* `title` *(string)*: Book title from clipping header.
* `author` *(string)*: Author string from clipping header.
* `type` *(string)*: Clipping type (`highlight`, `note`, `bookmark`).
* `page` *(int | null)*: Printed page number if present in header.
* `location` *(string | null)*: Position or location span (e.g. `530-532`).
* `added_at` *(string | null)*: Date string from clipping header.
* `text` *(string)*: Plaintext quote / note body.

### X-Ray & Structural Sidecars
* `xray` *(object | null)*: Parsed from `.xray` or `.asc`:
  * `characters` *(array)*: `{ id, name, description, count, occurrences: [{ start, length }] }`.
  * `topics` *(array)*: Terms/places glossary `{ id, name, description, occurrences }`.
  * `chapters` *(array)*: Structural chapter boundaries `{ id, name, start, end }`.
  * `stats` *(object)*: `{ total_characters, total_topics, total_occurrences }`.
* `popular_highlights` *(array | null)*: Parsed from `.phl`:
  * `[{ start, end, highlight_count }]`.
* `end_actions` *(object | null)*: Parsed from `.ea` / `.eal`:
  * Goodreads ratings, review summaries, follow-up book recommendations, and author bios.

### Granular Reading Telemetry (`telemetry` & `device_sessions`)
* `device_sessions` *(array)*: Parsed from `reading_sessions` in `fmcache.db`:
  * `start`, `end`: ISO datetime strings.
  * `minutes`: Session duration in minutes.
  * `startLoc`, `endLoc`: Reading start/end positions.
  * `complete`: Boolean indicating if the session completed the book.
* `telemetry` *(object)*: Event breakdown from `records` table:
  * `open_events`: `[{ time, datetime, position }]` (from `ereader_open_book`).
  * `close_events`: `[{ time, datetime, position, duration_ms }]` (from `ereader_close_book`).
  * `completion_events`: `[{ time, datetime }]` (from `eink_end_actions_class_instance`).
  * `raw_records`: Full list of raw fast-metrics event telemetry payloads.

---

## 3. CLI Tools

Standalone tools located in `reading-metadata/scripts/`:

1. `export_vocab.py`:
   ```bash
   python reading-metadata/scripts/export_vocab.py [PATH_TO_VOCAB_DB_OR_KINDLE]
   ```
   Exports `vocabulary_lookups.csv` containing word, stem, status, book title, ASIN, timestamp, and usage sentence.

2. `export_clippings.py`:
   ```bash
   python reading-metadata/scripts/export_clippings.py [PATH_TO_CLIPPINGS_OR_DOCS]
   ```
   Exports `clippings.csv` containing title, author, type, page, location, added date, and text.

3. `export_xray.py`:
   ```bash
   python reading-metadata/scripts/export_xray.py [DOCUMENTS_DIR]
   ```
   Exports `xray_summary.json` containing characters, topics, and occurrence metrics for all books with X-Ray data.
