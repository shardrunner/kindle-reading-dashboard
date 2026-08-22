# Calibre Plugin Migration & Architecture Reference

This document summarizes the Calibre plugin (`calibre-plugin/`) architecture and metadata integration for `kindle-reading-dashboard`.

---

## 1. Scope & Features

The Calibre plugin operates in dedicated **SSH (usbnet / Wi-Fi)** mode to pull complete on-device databases and sidecars directly from the Kindle without cloud reliance:

1. **Vocabulary Lookups Count** (`#kvocab`, int) — Number of dictionary lookups per book from `vocab.db`.
2. **Clippings Count** (`#kclippings`, int) — Number of quotes, notes, and bookmarks from `My Clippings.txt`.
3. **Pace Consistency / Std Dev** (`#kwpmstddev`, int) — Speed standard deviation derived from `timer.model`.
4. **Book Origin / Loan Type** (`#korigin`, text) — "Purchased", "Kindle Unlimited", or "Sideloaded" from `cc.db`.
5. **Reading Hours & Minutes** (`#kreadtime`, `#kreadmin`) — Derived from `timer.model`.
6. **Reading Pace** (`#kwpm`, `#kwpmall`) — Net reading speed and gross speed including pauses.
7. **Progress & Furthest Page** (`#kprogress`, `#kpage`) — Percentage completed and formatted page fraction.
8. **Words Read & Book Words** (`#kwords`, `#kbookwords`) — Timed words read and total book word counts.
9. **Active Sidecar Annotations Count** (`#kannots`) — Count of active highlights/notes in `.azw3r`/`.yjr`.
10. **Read Status** (`#kreadstatus`) — Consolidated `read`, `reading`, `abandoned`, `unread` incorporating `fmcache.db` and on-device presence.
11. **Last Read Date** (`#klastread`) — Aware UTC timestamp from `lpr`/`fpr`/`p_lastAccess`.
12. **Native Calibre Annotation Database Sync** (`db.set_annotations_for_book`) — Directly imports quotes, notes, and Kindle positions into Calibre's native annotations table.
13. **Non-Destructive Clippings & Vocab Synthesis** — Books removed from the Kindle's `cc.db` that still have entries in `My Clippings.txt` or `vocab.db` are synthesized and matched against the Calibre library, preserving all highlights and lookup counts.

---

## 2. Plugin Architecture & File Structure

The plugin is located in `calibre-plugin/` and is completely self-contained:

| File | Purpose |
|---|---|
| [`calibre-plugin/fields.py`](file:///home/michaelb/Documents/repos/external/kindle-reading-dashboard/calibre-plugin/fields.py) | **Single source of truth** for all importable columns (`FIELDS` list). |
| [`calibre-plugin/config.py`](file:///home/michaelb/Documents/repos/external/kindle-reading-dashboard/calibre-plugin/config.py) | SSH configuration dialog, persistent preferences (`JSONConfig`), and `Create missing columns…` helper. |
| [`calibre-plugin/engine.py`](file:///home/michaelb/Documents/repos/external/kindle-reading-dashboard/calibre-plugin/engine.py) | SSH transport (`paramiko` / system `ssh`), database/sidecar decoders, and per-book record builder. |
| [`calibre-plugin/ui.py`](file:///home/michaelb/Documents/repos/external/kindle-reading-dashboard/calibre-plugin/ui.py) | Toolbar action, background `ThreadedJob`, custom column writer, and native annotation sync. |
| [`calibre-plugin/vocab.py`](file:///home/michaelb/Documents/repos/external/kindle-reading-dashboard/calibre-plugin/vocab.py) | Bundled parser for `vocab.db` (Vocabulary Builder). |
| [`calibre-plugin/clippings.py`](file:///home/michaelb/Documents/repos/external/kindle-reading-dashboard/calibre-plugin/clippings.py) | Bundled parser for `My Clippings.txt`. |
| [`calibre-plugin/timer_stats.py`](file:///home/michaelb/Documents/repos/external/kindle-reading-dashboard/calibre-plugin/timer_stats.py) | Bundled calculation routines for pace variance, standard deviation, and outliers. |
| [`calibre-plugin/krds.py`](file:///home/michaelb/Documents/repos/external/kindle-reading-dashboard/calibre-plugin/krds.py) | Bundled binary KRDS sidecar parser. |
| [`calibre-plugin/build.py`](file:///home/michaelb/Documents/repos/external/kindle-reading-dashboard/calibre-plugin/build.py) | Packaging script: packages all modules into `kindle_reading_dashboard.zip`. |

---

## 3. Build & Verification

1. Run the build script to generate the plugin zip:
   ```bash
   cd calibre-plugin
   python build.py
   ```
2. Install the plugin in Calibre:
   ```bash
   calibre-customize -a kindle_reading_dashboard.zip
   ```
3. Test suite:
   ```bash
   uv run pytest
   ```
