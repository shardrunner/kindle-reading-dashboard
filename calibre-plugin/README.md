# Kindle Reading Dashboard — Calibre plugin

Imports reading metadata your Kindle stores **on-device** over SSH (usbnet/Wi-Fi) into Calibre custom columns, syncs highlights and notes to Calibre's native Annotations database, and launches the standalone web dashboard.

Per book it can fill:
* **Reading hours & minutes** (`#kreadtime`, `#kreadmin`)
* **Reading pace (WPM)** & **WPM incl. breaks** (`#kwpm`, `#kwpmall`)
* **Pace consistency / std dev** (`#kwpmstddev`)
* **Progress %** & **Furthest page** (`#kprogress`, `#kpage`)
* **Words read** & **Words in book** (`#kwords`, `#kbookwords`)
* **Highlights & notes count** (`#kannots`)
* **Clippings count** (`#kclippings`)
* **Vocabulary lookups count** (`#kvocab`)
* **Book origin / loan type** (`#korigin` — e.g. "Purchased", "Kindle Unlimited", "Sideloaded")
* **Read status** (`#kreadstatus` — `read`, `reading`, `abandoned`, `unread`)
* **Last read timestamp** (`#klastread`)

All decoded directly from the device's own databases and KRDS sidecars (`cc.db`, `fmcache.db`, `vocab.db`, `My Clippings.txt`, `.azw3f`/`.azw3r`, `.yjf`/`.yjr`, `.mbs`/`.mbp1`).

## Build & install

```bash
cd calibre-plugin
python build.py                                   # -> kindle_reading_dashboard.zip
calibre-customize -a kindle_reading_dashboard.zip # or: Calibre → Preferences → Plugins → Load from file
```

Restart Calibre. A **Kindle Reading** button appears on the toolbar.

## First run

1. **Configure…** (button menu):
   - **SSH Connection**: host, user, password, or key file (defaults to `192.168.15.244`, `root`/`kindle`).
   - **Fields to import**: tick the fields you want; each row has the column lookup name. Click **Create missing columns…** to create ticked columns in your Calibre library, then restart Calibre so they show.
   - **Sync highlights and notes**: check to sync clippings directly into Calibre's native Annotations database.
   - **dashboard.py**: path to `reader-dashboard/dashboard.py` (for *Open web dashboard*).
2. **Import reading stats (all books)**: syncs via SSH, decodes metadata, matches to your library, and writes the enabled columns.
3. **Refresh selected book(s)**: only updates rows for currently selected books.

## How matching works

Books are matched to your Calibre library by **Amazon ASIN** identifier (`amazon` / `mobi-asin` / `amazon_*`) first, then by **normalised title** (toggleable in preferences).

## Native Calibre Annotations

When annotation sync is enabled, clippings and notes from `My Clippings.txt` are imported directly into Calibre's native annotations table. You can view, search, and export them using Calibre's built-in **Browse Annotations** tool.
