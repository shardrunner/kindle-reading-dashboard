#!/usr/bin/env python3
"""
Kindle Reader Dashboard
=======================
Pulls the Kindle library DB (cc.db) + reading-metadata sidecars
(AZW3 .azw3f/.azw3r, KFX .yjf/.yjr, MOBI .mbs/.mbp1),
decodes them, and serves a local web UI:
  - a list of every book with basic metadata
  - a detail page per book with ALL metadata (cc.db + KRDS sidecars)

Usage:
    python dashboard.py serve              # SSH sync (default) + build + serve
    python dashboard.py serve --local D:/documents   # read from a USB/local folder
    python dashboard.py serve --no-sync    # reuse the existing cache, just build+serve
    python dashboard.py sync               # only pull files into cache/
    python dashboard.py build              # only (re)build web/library.json

Connection: SSH defaults to the device in ksh.py (192.168.15.244, root/kindle).

If the environment variable KINDLE_NAME is set a CACHE subdirectory named KINDLE_NAME will be used. This allows for having more than one kindle reader.
"""
import argparse
import datetime
import glob
import json
import logging
import os
import posixpath
import sqlite3
import sys
import webbrowser
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

KINDLE_NAME = os.environ.get("KINDLE_NAME", "")
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
CACHE = os.path.join(HERE, "cache", KINDLE_NAME)
WEB = os.path.join(HERE, "web")
KRDS_DIR = os.path.join(ROOT, "reading-metadata", "scripts")
SRC_DIR = os.path.join(ROOT, "src")
DB_PATH = os.path.join(CACHE, "cc.db")
FMCACHE_PATH = os.path.join(CACHE, "fmcache.db")
VOCAB_PATH = os.path.join(CACHE, "vocab.db")
DOCS_CACHE = os.path.join(CACHE, "documents")
CLIPPINGS_PATH = os.path.join(DOCS_CACHE, "My Clippings.txt")
THUMBNAILS_CACHE = os.path.join(CACHE, "thumbnails")
REMOTE_DOCS = "/mnt/us/documents"

# KRDS sidecar extensions, by container format: AZW3, KFX, legacy MOBI, and extra sidecars (X-Ray, End Actions, Popular Highlights).
# METRICS_* hold timer.model / book.info.store / page.history.store,
# READER_* hold annotations / font.prefs / apnx.key.
METRICS_EXTS = (".azw3f", ".yjf", ".mbs")
READER_EXTS = (".azw3r", ".yjr", ".mbp1")
EXTRA_SIDECAR_EXTS = (".xray", ".asc", ".phl", ".ea", ".eal", ".pdr", ".apnx")
SIDECAR_EXTS = METRICS_EXTS + READER_EXTS + EXTRA_SIDECAR_EXTS

if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)
from kindle_reading_dashboard.vocab import load_vocabulary  # noqa: E402
from kindle_reading_dashboard.clippings import parse_clippings, merge_clippings_bytes  # noqa: E402
from kindle_reading_dashboard.xray import parse_xray, parse_phl, parse_end_actions  # noqa: E402
from kindle_reading_dashboard.timer_stats import compute_timer_stats  # noqa: E402
from kindle_reading_dashboard.telemetry import parse_fmcache_telemetry  # noqa: E402

sys.path.insert(0, KRDS_DIR)
import krds  # noqa: E402  (the patched parser)

_log = logging.getLogger("krds")
_log.setLevel(logging.ERROR)

# Optional: highlight text extraction (azw3text/). When KRD_ASSEMBLE_AZW3 is set
# and an unencrypted .azw3 is reachable, the sync step assembles the book text so
# highlights show their actual words. Degrades gracefully if the module or
# KindleUnpack is missing.
AZW3TEXT_DIR = os.path.join(ROOT, "azw3text")
ASSEMBLE_AZW3 = os.environ.get("KRD_ASSEMBLE_AZW3", "").lower() in ("1", "true", "yes", "on")
BOOK_EXTS = (".azw3", ".azw", ".mobi")
try:
    sys.path.insert(0, AZW3TEXT_DIR)
    import extract_highlights as _hl  # noqa: E402
    import assemble_azw3_text as _asm  # noqa: E402
except Exception:                      # module not present -> feature just off
    _hl = _asm = None


# --------------------------------------------------------------------------- #
#  SSH sync (single persistent connection, streams files via `cat`)
# --------------------------------------------------------------------------- #
def _ssh_connect():
    import paramiko
    sys.path.insert(0, ROOT)
    import ksh  # HOST / USER / PW live here
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    # ksh.connect_kwargs() handles password AND public-key login (key-only
    # devices with password auth disabled). Falls back to legacy kwargs.
    if hasattr(ksh, "connect_kwargs"):
        c.connect(ksh.HOST, **ksh.connect_kwargs())
    else:
        c.connect(ksh.HOST, username=ksh.USER, password=ksh.PW,
                  timeout=15, look_for_keys=False, allow_agent=False)
    return c, ksh.HOST


def _shq(path):
    """Single-quote a path for the remote sh, escaping embedded single quotes."""
    return "'" + path.replace("'", "'\\''") + "'"


def _ssh_read(c, remote, retries=3):
    last = b""
    for _ in range(retries):
        _in, out, err = c.exec_command("cat %s" % _shq(remote))
        data = out.channel.makefile("rb").read()
        out.channel.recv_exit_status()
        if data:
            return data
        last = data
    return last


def sync_ssh():
    os.makedirs(CACHE, exist_ok=True)
    c, host = _ssh_connect()
    print("connected to %s" % host)
    # 1) the library DB
    db = _ssh_read(c, "/var/local/cc.db")
    with open(DB_PATH, "wb") as f:
        f.write(db)
    print("cc.db (%d bytes)" % len(db))
    # 1b) fast-metrics cache holds the modern (KPP) read-state marks + device
    #     reading sessions, which are NOT in cc.db. Best-effort.
    try:
        fm = _ssh_read(c, "/mnt/us/system/fmcache/fmcache.db")
        if fm:
            with open(FMCACHE_PATH, "wb") as f:
                f.write(fm)
            print("fmcache.db (%d bytes)" % len(fm))
    except Exception as e:
        print("fmcache.db skipped (%s)" % e)
    # 1c) Vocabulary Builder DB (looked-up words and sentences)
    try:
        vdb = _ssh_read(c, "/mnt/us/system/vocabulary/vocab.db")
        if vdb:
            with open(VOCAB_PATH, "wb") as f:
                f.write(vdb)
            print("vocab.db (%d bytes)" % len(vdb))
    except Exception as e:
        print("vocab.db skipped (%s)" % e)
    # 1d) My Clippings.txt (universal highlights, notes, bookmarks)
    try:
        clip = _ssh_read(c, "/mnt/us/documents/My Clippings.txt")
        if clip:
            os.makedirs(DOCS_CACHE, exist_ok=True)
            if os.path.isfile(CLIPPINGS_PATH):
                try:
                    with open(CLIPPINGS_PATH, "rb") as f:
                        old_clip = f.read()
                    merged_clip = merge_clippings_bytes(old_clip, clip)
                except Exception as e:
                    print("warning: failed to merge existing My Clippings.txt: %s" % e)
                    merged_clip = clip
            else:
                merged_clip = clip
            with open(CLIPPINGS_PATH, "wb") as f:
                f.write(merged_clip)
            print("My Clippings.txt (%d bytes)" % len(merged_clip))
    except Exception as e:
        print("My Clippings.txt skipped (%s)" % e)
    # 1e) Cover thumbnails
    try:
        os.makedirs(THUMBNAILS_CACHE, exist_ok=True)
        _in, out, _e = c.exec_command("find /mnt/us/system/thumbnails -type f -name '*.jpg'")
        t_files = [l for l in out.read().decode("utf-8", "replace").splitlines() if l.strip()]
        if t_files:
            for r_thumb in t_files:
                t_data = _ssh_read(c, r_thumb)
                if t_data:
                    with open(os.path.join(THUMBNAILS_CACHE, posixpath.basename(r_thumb)), "wb") as f:
                        f.write(t_data)
            print("synced %d cover thumbnails" % len(t_files))
    except Exception as e:
        print("thumbnails skipped (%s)" % e)
    # 2) every sidecar under documents (metrics, reader, xray, phl, ea, apnx)
    find_expr = " -o ".join("-name '*%s'" % ext for ext in SIDECAR_EXTS)
    _in, out, _e = c.exec_command(
        "find '%s' \\( %s \\)" % (REMOTE_DOCS, find_expr))
    files = [l for l in out.read().decode("utf-8", "replace").splitlines() if l.strip()]
    print("found %d sidecars" % len(files))
    for i, remote in enumerate(files, 1):
        rel = posixpath.relpath(remote, REMOTE_DOCS)
        local = os.path.join(DOCS_CACHE, *rel.split("/"))
        os.makedirs(os.path.dirname(local), exist_ok=True)
        data = _ssh_read(c, remote)
        with open(local, "wb") as f:
            f.write(data)
        if i % 10 == 0 or i == len(files):
            print("  %d/%d" % (i, len(files)))

    # 3) optionally pull the .azw3 for annotated books and assemble their text
    if ASSEMBLE_AZW3:
        def _ssh_azw3(sdr_local):
            rel = os.path.relpath(sdr_local, DOCS_CACHE).replace(os.sep, "/")
            base = rel[:-4] if rel.endswith(".sdr") else rel
            for ext in BOOK_EXTS:
                data = _ssh_read(c, posixpath.join(REMOTE_DOCS, base + ext))
                if data:
                    return data
            return None
        assemble_pass(_ssh_azw3)

    c.close()
    print("sync complete -> %s" % CACHE)


def sync_local(docs):
    """Mirror cc.db + sidecars from a locally-mounted Kindle (e.g. D:/documents)."""
    import shutil
    os.makedirs(DOCS_CACHE, exist_ok=True)
    root = os.path.dirname(os.path.normpath(docs))

    # sidecars
    n = 0
    for pat in ["**/*" + ext for ext in SIDECAR_EXTS]:
        for src in glob.glob(os.path.join(docs, pat), recursive=True):
            rel = os.path.relpath(src, docs)
            dst = os.path.join(DOCS_CACHE, rel)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(src, dst)
            n += 1
    print("copied %d sidecars from %s" % (n, docs))

    # vocab.db
    vocab_src = os.path.join(root, "system", "vocabulary", "vocab.db")
    if os.path.isfile(vocab_src):
        shutil.copy2(vocab_src, VOCAB_PATH)
        print("copied vocab.db")

    # My Clippings.txt
    clip_src = os.path.join(docs, "My Clippings.txt")
    if os.path.isfile(clip_src):
        try:
            with open(clip_src, "rb") as f:
                new_clip = f.read()
            if os.path.isfile(CLIPPINGS_PATH):
                try:
                    with open(CLIPPINGS_PATH, "rb") as f:
                        old_clip = f.read()
                    merged_clip = merge_clippings_bytes(old_clip, new_clip)
                except Exception as e:
                    print("warning: failed to merge existing My Clippings.txt: %s" % e)
                    merged_clip = new_clip
            else:
                merged_clip = new_clip
            with open(CLIPPINGS_PATH, "wb") as f:
                f.write(merged_clip)
            print("copied My Clippings.txt (%d bytes)" % len(merged_clip))
        except Exception as e:
            print("warning: failed to copy My Clippings.txt: %s" % e)

    # thumbnails
    thumb_dir = os.path.join(root, "system", "thumbnails")
    if os.path.isdir(thumb_dir):
        os.makedirs(THUMBNAILS_CACHE, exist_ok=True)
        t_count = 0
        for f in os.listdir(thumb_dir):
            if f.lower().endswith((".jpg", ".jpeg", ".png")):
                shutil.copy2(os.path.join(thumb_dir, f), os.path.join(THUMBNAILS_CACHE, f))
                t_count += 1
        print("copied %d thumbnails" % t_count)

    # fmcache / cc.db if present on USB partition
    for src, dst in ((os.path.join(root, "cc.db"), DB_PATH),
                     (os.path.join(root, "system", "fmcache", "fmcache.db"), FMCACHE_PATH)):
        if os.path.isfile(src):
            shutil.copy2(src, dst)

    # assemble text for annotated books straight from the local .azw3 files
    if ASSEMBLE_AZW3:
        def _local_azw3(sdr_local):
            rel = os.path.relpath(sdr_local, DOCS_CACHE)
            base = rel[:-4] if rel.endswith(".sdr") else rel
            for ext in BOOK_EXTS:
                src = os.path.join(docs, base + ext)
                if os.path.isfile(src):
                    with open(src, "rb") as f:
                        return f.read()
            return None
        assemble_pass(_local_azw3)

    if not os.path.exists(DB_PATH):
        print("WARNING: %s missing. cc.db is not on the USB partition; pull it once "
              "via SSH (python ksh.py get /var/local/cc.db reader-dashboard/cache/cc.db)."
              % DB_PATH)


# --------------------------------------------------------------------------- #
#  Decode + build library.json
# --------------------------------------------------------------------------- #
def decode_sidecar(path):
    try:
        with open(path, "rb") as f:
            data = f.read()
        return krds.KindleReaderDataStore(_log, data).deserialize()
    except Exception as e:
        return {"_error": "%s: %s" % (type(e).__name__, e)}


# --------------------------------------------------------------------------- #
#  Assembled book text -> highlight text (optional, azw3text/)
# --------------------------------------------------------------------------- #
def _assembled_path(sdr_local):
    return os.path.join(sdr_local, "assembled_text.dat")


def load_assembled(sdr_local):
    """Return cached assembled book text (bytes) for a .sdr dir, or None."""
    if not sdr_local:
        return None
    p = _assembled_path(sdr_local)
    if os.path.exists(p):
        try:
            with open(p, "rb") as f:
                return f.read()
        except OSError:
            pass
    return None


def _iter_cached_sdr():
    if not os.path.isdir(DOCS_CACHE):
        return
    for dirpath, dirnames, _files in os.walk(DOCS_CACHE):
        for d in dirnames:
            if d.endswith(".sdr"):
                yield os.path.join(dirpath, d)


def _first_azw3r(sdr_local):
    for f in os.listdir(sdr_local):
        if f.endswith(READER_EXTS):
            return decode_sidecar(os.path.join(sdr_local, f))
    return None


def ensure_assembled(sdr_local, azw3r_obj, get_azw3_bytes):
    """Build + cache assembled_text.dat for one book if it has annotations.

    get_azw3_bytes() must return the raw .azw3 bytes (or None). Returns True if a
    new assembled_text.dat was written. No-op unless KRD_ASSEMBLE_AZW3 is set and
    the azw3text module imported.
    """
    if not (_asm and ASSEMBLE_AZW3):
        return False
    if os.path.exists(_assembled_path(sdr_local)):
        return False
    if not (_hl and _hl.has_text_annotations(azw3r_obj)):
        return False                     # only bookmarks (or none) -> don't fetch the book
    import tempfile
    tmp = None
    try:
        data = get_azw3_bytes()
    except Exception as e:
        print("  azw3 fetch failed: %s" % e)
        return False
    if not data:
        return False
    try:
        with tempfile.NamedTemporaryFile(suffix=".azw3", delete=False) as tf:
            tf.write(data)
            tmp = tf.name
        assembled = _asm.assemble_azw3_text(tmp)
        with open(_assembled_path(sdr_local), "wb") as f:
            f.write(assembled)
        print("  assembled %s" % os.path.relpath(sdr_local, CACHE))
        return True
    except _asm.AssembleError as e:
        print("  assemble skipped (%s): %s" % (os.path.basename(sdr_local), e))
    except Exception as e:
        print("  assemble error (%s): %s" % (os.path.basename(sdr_local), e))
    finally:
        if tmp and os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass
    return False


def assemble_pass(resolver):
    """Walk cached .sdr dirs; assemble text for annotated books missing it.

    resolver(sdr_local) -> raw azw3 bytes or None.
    """
    if not (ASSEMBLE_AZW3 and _asm):
        return
    if not _hl:
        print("KRD_ASSEMBLE_AZW3 set but azw3text/ not importable - skipping")
        return
    n = 0
    for sdr_local in _iter_cached_sdr():
        if os.path.exists(_assembled_path(sdr_local)):
            continue
        azw3r = _first_azw3r(sdr_local)
        if not _hl.has_text_annotations(azw3r):
            continue
        if ensure_assembled(sdr_local, azw3r, lambda s=sdr_local: resolver(s)):
            n += 1
    if n:
        print("assembled text for %d annotated book(s)" % n)


def _jload(s, default=None):
    if not s:
        return default
    try:
        return json.loads(s)
    except Exception:
        return default


def _author(row):
    cr = _jload(row.get("j_credits"), [])
    if cr and isinstance(cr, list):
        first = cr[0]
        nm = first.get("name") if isinstance(first, dict) else None
        if isinstance(nm, dict):
            return nm.get("display") or nm.get("collation") or ""
        if isinstance(nm, str):
            return nm
    return row.get("p_credits_0_name_collation") or ""


def _stats_from_timer(tm, bi):
    """Derive human numbers from timer.model + book.info.store."""
    out = {}
    if not isinstance(tm, dict):
        return out
    tt = tm.get("totalTime") or 0
    tw = tm.get("totalWords") or 0
    tp = tm.get("totalPercent") or 0.0
    mins = tt / 60000.0
    out["minutes"] = round(mins, 1)
    out["hours"] = round(mins / 60.0, 2)
    out["words_read"] = tw
    out["percent_read"] = round(tp * 100, 1)
    out["wpm_overall"] = round(tw / mins) if mins else 0
    # clean reading speed = words/min across the normal distributions
    ac = tm.get("averageCalculator") or {}
    dists = ac.get("normalDistributions") or []
    s = sum(d.get("sum", 0) for d in dists if isinstance(d, dict))
    n = sum(d.get("count", 0) for d in dists if isinstance(d, dict))
    out["wpm_reading"] = round(s / n) if n else out["wpm_overall"]
    out["speed_samples"] = n
    if isinstance(bi, dict):
        out["book_words"] = bi.get("numberOfWords", 0)
    return out


def load_fmcache():
    """Parse fmcache.db (fast-metrics) for modern read-state marks + device
    reading sessions. Returns {read_state:{asin:..}, sessions:{asin:[..]},
    aggregate:{read,manual_unread,unknown}}. Empty if file absent."""
    out = {"read_state": {}, "sessions": {}, "aggregate": None, "records": {}}
    if not os.path.exists(FMCACHE_PATH):
        return out
    try:
        con = sqlite3.connect(FMCACHE_PATH)
        cur = con.cursor()
    except sqlite3.Error:
        return out
    # read-state marks (latest per asin wins, by created_timestamp)
    latest = {}
    try:
        for rec, ts in cur.execute(
                "SELECT record, created_timestamp FROM records "
                "WHERE schema_name='mar_content_readstate_update_success'"):
            d = json.loads(rec)
            asin = d.get("updated_asin")
            if asin and ts >= latest.get(asin, -1):
                latest[asin] = ts
                out["read_state"][asin] = d.get("read_state")  # READ / UNREAD
    except (sqlite3.Error, ValueError):
        pass
    # all raw records grouped by the book they reference (asin/cde_key/book_asin)
    try:
        for sch, rec, ts in cur.execute(
                "SELECT schema_name, record, created_timestamp FROM records"):
            try:
                d = json.loads(rec)
            except ValueError:
                continue
            asin = (d.get("updated_asin") or d.get("cde_key")
                    or d.get("book_asin") or d.get("asin"))
            if asin:
                out["records"].setdefault(asin, []).append(
                    {"schema": sch, "time": ts, "data": d})
    except sqlite3.Error:
        pass
    # library-wide aggregate (last one)
    try:
        rows = cur.execute("SELECT record FROM records WHERE "
                           "schema_name='mar_book_read_stats'").fetchall()
        if rows:
            out["aggregate"] = json.loads(rows[-1][0])
    except (sqlite3.Error, ValueError):
        pass
    # device reading sessions
    try:
        for (sess,) in cur.execute("SELECT session FROM reading_sessions"):
            p = json.loads(sess).get("payload", {})
            asin = p.get("asin")
            if not asin:
                continue
            st, en = p.get("start_timestamp"), p.get("end_timestamp")
            out["sessions"].setdefault(asin, []).append({
                "start": datetime.datetime.fromtimestamp(st / 1000).isoformat() if st else None,
                "end": datetime.datetime.fromtimestamp(en / 1000).isoformat() if en else None,
                "minutes": round((en - st) / 60000.0, 1) if (st and en) else None,
                "startLoc": p.get("start_reading_location"),
                "endLoc": p.get("end_reading_location"),
                "complete": p.get("is_complete"),
            })
    except (sqlite3.Error, ValueError):
        pass
    con.close()
    return out


def _norm(s):
    return "".join(ch for ch in (s or "").lower() if ch.isalnum())


def _load_existing_archive(cache_dir, web_dir):
    """Load previously saved archive.json (or fallback to web/library.json)."""
    candidates = [
        os.path.join(cache_dir, "archive.json"),
        os.path.join(web_dir, "library.json"),
    ]
    for p in candidates:
        if os.path.isfile(p):
            try:
                with open(p, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict) and "books" in data and isinstance(data["books"], list):
                    return data["books"]
                else:
                    print("warning: invalid archive format in %s" % p)
            except Exception as e:
                print("warning: failed to read %s: %s" % (p, e))
    return []


def build():
    os.makedirs(WEB, exist_ok=True)
    if not os.path.exists(DB_PATH):
        sys.exit("cc.db not found in cache. Run 'sync' first.")
    fm = load_fmcache()
    vocab_data = load_vocabulary(VOCAB_PATH)
    clippings_data = parse_clippings(CLIPPINGS_PATH)
    telemetry_data = parse_fmcache_telemetry(FMCACHE_PATH)

    # Scan available cover thumbnails
    thumbnails_map = {}
    if os.path.isdir(THUMBNAILS_CACHE):
        for f in os.listdir(THUMBNAILS_CACHE):
            if f.lower().endswith((".jpg", ".jpeg", ".png")):
                thumbnails_map[f] = "thumbnails/%s" % f
                parts = f.split("_")
                if len(parts) >= 2:
                    thumbnails_map[parts[1]] = "thumbnails/%s" % f

    # Load existing archive to ensure deleted books are preserved
    existing_books = _load_existing_archive(CACHE, WEB)
    archived_by_cde = {}
    archived_by_guid = {}
    archived_by_uuid = {}
    archived_by_norm = {}

    for b in existing_books:
        cde = b.get("cdeKey")
        guid = b.get("guid")
        uuid_val = b.get("uuid")
        nt = _norm(b.get("title"))
        if cde:
            archived_by_cde.setdefault(str(cde), []).append(b)
        if guid:
            archived_by_guid.setdefault(str(guid), []).append(b)
        if uuid_val and not str(uuid_val).startswith("synthetic-"):
            archived_by_uuid[str(uuid_val)] = b
        if nt:
            archived_by_norm.setdefault(nt, []).append(b)

    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    cur = con.cursor()

    # series membership: cdeKey -> {seriesId, position label}
    series_of = {}
    try:
        for r in cur.execute("SELECT d_itemCdeKey, d_seriesId, d_itemPositionLabel, "
                             "d_itemPosition FROM Series"):
            series_of[r[0]] = {"seriesId": r[1], "label": r[2], "pos": r[3]}
    except sqlite3.Error:
        pass
    # series container names: seriesId(asin/cdeGroup) -> title
    series_name = {}
    try:
        for r in cur.execute("SELECT p_cdeKey, p_cdeGroup, p_titles_0_nominal FROM "
                             "Entries WHERE p_type='Entry:Item:Series'"):
            for k in (r[0], r[1]):
                if k:
                    series_name[k] = r[2]
    except sqlite3.Error:
        pass

    cols = [d[1] for d in cur.execute("PRAGMA table_info(Entries)")]
    rows = cur.execute(
        "SELECT * FROM Entries WHERE p_type='Entry:Item'").fetchall()

    active_books = []
    matched_asins = set()
    matched_guids = set()
    matched_uuids = set()
    matched_norm_titles = set()
    matched_archived_records = set()
    matched_clipping_titles = set()

    for row in rows:
        r = {k: row[k] for k in cols}
        loc = r.get("p_location") or ""
        # locate sidecars: <loc minus ext>.sdr/  under the cache
        sidecar = {"azw3f": None, "azw3r": None}
        xray_data = {}
        phl_data = []
        ea_data = {}
        sdr_local = None
        if loc.startswith("/mnt/us/"):
            rel = loc[len("/mnt/us/"):]              # documents/.../book.azw3
            base, _ext = os.path.splitext(rel)
            sdr_rel = base + ".sdr"
            sdr_local = os.path.join(CACHE, *sdr_rel.split("/"))
            if os.path.isdir(sdr_local):
                for f in os.listdir(sdr_local):
                    p = os.path.join(sdr_local, f)
                    if f.endswith(METRICS_EXTS):
                        sidecar["azw3f"] = decode_sidecar(p)
                    elif f.endswith(READER_EXTS):
                        sidecar["azw3r"] = decode_sidecar(p)
                    elif f.endswith((".xray", ".asc")) and not xray_data.get("characters"):
                        xray_data = parse_xray(p)
                    elif f.endswith(".phl") and not phl_data:
                        phl_data = parse_phl(p)
                    elif f.endswith((".ea", ".eal")) and not ea_data:
                        ea_data = parse_end_actions(p)

        azw3f = sidecar["azw3f"] or {}
        azw3r = sidecar["azw3r"] or {}
        tm = azw3f.get("timer.model")
        bi = azw3f.get("book.info.store")
        stats = compute_timer_stats(tm, bi)

        # annotations (+ the highlighted text itself, if the book was assembled)
        assembled = load_assembled(sdr_local)
        if _hl:
            annots = (_hl.extract_highlights(assembled, azw3r)
                      if assembled else _hl.annotations_from_azw3r(azw3r))
        else:
            annots = []
            aco = (azw3r.get("annotation.cache.object") or {})
            if isinstance(aco, dict):
                for cls, items in aco.items():
                    if isinstance(items, list):
                        for it in items:
                            annots.append({"type": cls.split(".")[-1], **it})

        cde = r.get("p_cdeKey")
        guid = r.get("p_guid")
        ser = series_of.get(cde)
        # modern read-state (fmcache) overrides legacy cc.db p_readState
        fm_rs = fm["read_state"].get(cde)            # 'READ' / 'UNREAD' / None
        dev_sessions = sorted(fm["sessions"].get(cde, []), key=lambda s: s["start"] or "")
        rstate = r.get("p_readState")
        pct_finished = r.get("p_percentFinished")
        if fm_rs == "READ" or rstate == 2 or (pct_finished is not None and pct_finished >= 93.0):
            read_status = "read"
        elif fm_rs == "UNREAD":
            read_status = "unread"
        elif rstate == 1 or (pct_finished is not None and pct_finished > 0.0):
            read_status = "reading"
        else:
            read_status = "unread"

        title = r.get("p_titles_0_nominal") or "(ללא כותרת)"
        norm_title = _norm(title)

        has_sidecar = bool(tm or azw3r)

        # Merge with archived record if available (preserve stats if sidecars were cleared)
        archived_match = None
        u = r.get("p_uuid")
        if u and str(u) in archived_by_uuid:
            archived_match = archived_by_uuid[str(u)]
        elif guid and str(guid) in archived_by_guid and len(archived_by_guid[str(guid)]) == 1:
            archived_match = archived_by_guid[str(guid)][0]
        elif cde and str(cde) in archived_by_cde and len(archived_by_cde[str(cde)]) == 1:
            archived_match = archived_by_cde[str(cde)][0]
        elif norm_title and norm_title in archived_by_norm and len(archived_by_norm[norm_title]) == 1:
            candidate = archived_by_norm[norm_title][0]
            cand_author = _norm(candidate.get("author"))
            row_author = _norm(_author(r))
            if cand_author and row_author and cand_author == row_author:
                archived_match = candidate

        if archived_match:
            matched_archived_records.add(id(archived_match))

        book_vocab = (vocab_data["by_book"].get(cde)
                      or (vocab_data["by_book"].get(guid) if guid else [])
                      or vocab_data["by_title"].get(norm_title, [])
                      or [])
        book_clippings = clippings_data["by_title"].get(norm_title, [])
        if not book_clippings and archived_match:
            arch_nt = _norm(archived_match.get("title"))
            if arch_nt and arch_nt in clippings_data["by_title"]:
                book_clippings = clippings_data["by_title"][arch_nt]
        book_thumb = thumbnails_map.get(cde) or (thumbnails_map.get(guid) if guid else None)
        book_telemetry = telemetry_data["books"].get(cde, {})

        if archived_match:
            if not has_sidecar and archived_match.get("has_sidecar"):
                stats = archived_match.get("stats", {})
                has_sidecar = True
                if archived_match.get("azw3f"):
                    azw3f = archived_match["azw3f"]
                if archived_match.get("azw3r"):
                    azw3r = archived_match["azw3r"]
            if not annots and archived_match.get("annotations"):
                annots = archived_match["annotations"]
            if not xray_data and archived_match.get("xray"):
                xray_data = archived_match["xray"]
            if not phl_data and archived_match.get("popular_highlights"):
                phl_data = archived_match["popular_highlights"]
            if not ea_data and archived_match.get("end_actions"):
                ea_data = archived_match["end_actions"]
            if not book_clippings and archived_match.get("clippings"):
                book_clippings = archived_match["clippings"]
            if not book_vocab and archived_match.get("vocabulary"):
                book_vocab = archived_match["vocabulary"]
            if archived_match.get("read_status") == "read" and read_status != "reading":
                read_status = "read"

        if book_clippings:
            if norm_title in clippings_data["by_title"]:
                matched_clipping_titles.add(norm_title)
            if archived_match:
                arch_nt = _norm(archived_match.get("title"))
                if arch_nt and arch_nt in clippings_data["by_title"]:
                    matched_clipping_titles.add(arch_nt)

        book = {
            "uuid": r.get("p_uuid"),
            "title": title,
            "author": _author(r),
            "cdeKey": cde,
            "cdeType": r.get("p_cdeType"),
            "guid": guid,
            "publisher": r.get("p_publisher"),
            "language": r.get("p_languages_0"),
            "publicationDate": r.get("p_publicationDate"),
            "addedDate": r.get("p_modificationTime"),
            "originType": r.get("p_originType"),
            "isDRMProtected": bool(r.get("p_isDRMProtected")),
            "isIndexed": bool(r.get("p_contentIndexedState") == 1),
            "diskUsage": r.get("p_diskUsage"),
            "contentSize": r.get("p_contentSize"),
            "watermark": r.get("p_watermark"),
            "mimeType": r.get("p_mimeType"),
            "thumbnail": book_thumb,
            "percentFinished": r.get("p_percentFinished"),
            "readState": r.get("p_readState"),
            "read_status": read_status,          # read / reading / unread (fmcache-aware)
            "fm_read_state": fm_rs,              # READ / UNREAD / None (modern mark)
            "dictionary_override": azw3r.get("dictionary"),
            "device_sessions": dev_sessions,     # from fmcache reading_sessions
            "telemetry": book_telemetry,
            "fmcache_raw": {                     # raw data from the new DB (fmcache)
                "read_state": fm_rs,
                "reading_sessions": dev_sessions,
                "records": fm["records"].get(cde, []),
            },
            "lastAccess": r.get("p_lastAccess"),
            "location": loc,
            "isArchived": r.get("p_isArchived"),
            "series": {
                "label": ser["label"] if ser else None,
                "name": series_name.get(ser["seriesId"]) if ser else None,
                "seriesId": ser["seriesId"] if ser else None,
            } if ser else None,
            "stats": stats,
            "annotations": annots,
            "vocabulary": book_vocab,
            "clippings": book_clippings,
            "xray": xray_data if (xray_data.get("characters") or xray_data.get("topics")) else None,
            "popular_highlights": phl_data if phl_data else None,
            "end_actions": ea_data if ea_data else None,
            "has_sidecar": has_sidecar,
            "on_device": True,
            # raw blobs for the detail page
            "cc_raw": {k: v for k, v in r.items() if v is not None},
            "azw3f": azw3f,
            "azw3r": azw3r,
        }
        active_books.append(book)
        if cde:
            matched_asins.add(str(cde))
        if guid:
            matched_guids.add(str(guid))
        if r.get("p_uuid"):
            matched_uuids.add(str(r["p_uuid"]))
        if norm_title:
            matched_norm_titles.add(norm_title)

    con.close()

    # Process archived books that are no longer in cc.db (deleted from Kindle)
    archived_books_to_keep = []
    for b in existing_books:
        if id(b) in matched_archived_records:
            continue

        cde = b.get("cdeKey")
        guid = b.get("guid")
        uuid_val = b.get("uuid")
        nt = _norm(b.get("title"))

        if uuid_val and str(uuid_val) in matched_uuids:
            continue
        if guid and str(guid) in matched_guids and len(archived_by_guid.get(str(guid), [])) == 1:
            continue
        if cde and str(cde) in matched_asins and len(archived_by_cde.get(str(cde), [])) == 1:
            continue

        b_copy = dict(b)
        b_copy["on_device"] = False

        if b_copy.get("read_status") == "reading":
            b_copy["read_status"] = "abandoned"

        if nt:
            new_clips = clippings_data["by_title"].get(nt, [])
            if new_clips:
                b_copy["clippings"] = new_clips
                matched_clipping_titles.add(nt)
            new_vocab = (vocab_data["by_book"].get(cde)
                         or (vocab_data["by_book"].get(guid) if guid else [])
                         or vocab_data["by_title"].get(nt, []))
            if new_vocab:
                b_copy["vocabulary"] = new_vocab

        if cde and cde in telemetry_data.get("books", {}):
            b_copy["telemetry"] = telemetry_data["books"][cde]

        if cde:
            matched_asins.add(str(cde))
        if guid:
            matched_guids.add(str(guid))
        if uuid_val:
            matched_uuids.add(str(uuid_val))
        if nt:
            matched_norm_titles.add(nt)

        archived_books_to_keep.append(b_copy)

    # Process unmatched books from vocab.db (BOOK_INFO)
    synthetic_books = []
    vocab_books = vocab_data.get("books", {})
    for bid, b_info in vocab_books.items():
        asin = b_info.get("asin")
        guid = b_info.get("guid")
        v_title = b_info.get("title") or ""
        v_author = b_info.get("authors") or ""
        v_norm = _norm(v_title)
        if (asin and str(asin) in matched_asins) or (guid and str(guid) in matched_guids) or (v_norm and v_norm in matched_norm_titles):
            continue

        book_vocab = (vocab_data["by_book"].get(asin)
                      or (vocab_data["by_book"].get(guid) if guid else [])
                      or vocab_data["by_title"].get(v_norm, []))
        book_clippings = clippings_data["by_title"].get(v_norm, [])
        if book_clippings:
            matched_clipping_titles.add(v_norm)

        if asin:
            matched_asins.add(str(asin))
        if guid:
            matched_guids.add(str(guid))
        if v_norm:
            matched_norm_titles.add(v_norm)

        if book_vocab or book_clippings:
            book_thumb = thumbnails_map.get(asin) or (thumbnails_map.get(guid) if guid else None)
            book_telemetry = telemetry_data["books"].get(asin, {}) if asin else {}
            synthetic_books.append({
                "uuid": "synthetic-" + (asin or v_norm),
                "title": v_title,
                "author": v_author,
                "cdeKey": asin,
                "cdeType": "EBOK" if asin else None,
                "guid": guid,
                "publisher": None,
                "language": b_info.get("lang"),
                "publicationDate": None,
                "addedDate": None,
                "originType": None,
                "isDRMProtected": False,
                "isIndexed": False,
                "diskUsage": None,
                "contentSize": None,
                "watermark": None,
                "mimeType": None,
                "thumbnail": book_thumb,
                "percentFinished": None,
                "readState": None,
                "read_status": "read" if fm["read_state"].get(asin) == "READ" else "unread",
                "fm_read_state": fm["read_state"].get(asin),
                "dictionary_override": None,
                "device_sessions": fm["sessions"].get(asin, []),
                "telemetry": book_telemetry,
                "fmcache_raw": {
                    "read_state": fm["read_state"].get(asin),
                    "reading_sessions": fm["sessions"].get(asin, []),
                    "records": fm["records"].get(asin, []),
                },
                "lastAccess": None,
                "location": None,
                "isArchived": None,
                "series": None,
                "stats": {},
                "annotations": [],
                "vocabulary": book_vocab,
                "clippings": book_clippings,
                "xray": None,
                "popular_highlights": None,
                "end_actions": None,
                "has_sidecar": False,
                "cc_raw": {},
                "azw3f": {},
                "azw3r": {},
                "on_device": False,
            })

    # Process unmatched clippings from My Clippings.txt
    for norm_title, clip_list in clippings_data.get("by_title", {}).items():
        if norm_title in matched_norm_titles or norm_title in matched_clipping_titles:
            continue
        matched_norm_titles.add(norm_title)
        matched_clipping_titles.add(norm_title)
        first_clip = clip_list[0] if clip_list else {}
        title = first_clip.get("title") or norm_title
        author = first_clip.get("author") or ""
        book_vocab = vocab_data["by_title"].get(norm_title, [])

        synthetic_books.append({
            "uuid": "synthetic-" + norm_title,
            "title": title,
            "author": author,
            "cdeKey": None,
            "cdeType": None,
            "guid": None,
            "publisher": None,
            "language": None,
            "publicationDate": None,
            "addedDate": None,
            "originType": None,
            "isDRMProtected": False,
            "isIndexed": False,
            "diskUsage": None,
            "contentSize": None,
            "watermark": None,
            "mimeType": None,
            "thumbnail": None,
            "percentFinished": None,
            "readState": None,
            "read_status": "unread",
            "fm_read_state": None,
            "dictionary_override": None,
            "device_sessions": [],
            "telemetry": {},
            "fmcache_raw": {"read_state": None, "reading_sessions": [], "records": []},
            "lastAccess": None,
            "location": None,
            "isArchived": None,
            "series": None,
            "stats": {},
            "annotations": [],
            "vocabulary": book_vocab,
            "clippings": clip_list,
            "xray": None,
            "popular_highlights": None,
            "end_actions": None,
            "has_sidecar": False,
            "cc_raw": {},
            "azw3f": {},
            "azw3r": {},
            "on_device": False,
        })

    all_books = active_books + archived_books_to_keep + synthetic_books

    # sort: most-read first
    all_books.sort(key=lambda b: -(b.get("stats", {}).get("minutes") or 0))

    unmatched_clippings = sum(len(b.get("clippings") or []) for b in synthetic_books)
    unmatched_clipping_titles = sum(1 for b in synthetic_books if b.get("clippings"))
    clippings_data["stats"]["unmatched_clippings"] = unmatched_clippings
    clippings_data["stats"]["unmatched_titles"] = unmatched_clipping_titles

    totals = {
        "books": len(all_books),
        "on_device_books": sum(1 for b in all_books if b.get("on_device")),
        "archived_books": sum(1 for b in all_books if not b.get("on_device")),
        "with_sidecar": sum(1 for b in all_books if b.get("has_sidecar")),
        "hours": round(sum((b.get("stats", {}).get("minutes") or 0) for b in all_books) / 60, 1),
        "words": sum((b.get("stats", {}).get("words_read") or 0) for b in all_books),
        "annotations": sum(len(b.get("annotations") or []) for b in all_books),
        "read": sum(1 for b in all_books if b.get("read_status") == "read"),
        "reading": sum(1 for b in all_books if b.get("read_status") == "reading"),
        "vocabulary_words": vocab_data["stats"]["total_words"],
        "vocabulary_lookups": vocab_data["stats"]["total_lookups"],
        "clippings_count": clippings_data["stats"]["total_clippings"],
        "unmatched_clippings_count": unmatched_clippings,
        "fm_aggregate": fm["aggregate"],   # account-wide {read, manual_unread, unknown}
    }
    tmin = sum((b.get("stats", {}).get("minutes") or 0) for b in all_books)
    twords = totals["words"]
    totals["avg_wpm"] = round(twords / tmin) if tmin else 0

    out = {
        "totals": totals,
        "vocabulary": {
            "stats": vocab_data["stats"],
            "words": vocab_data["words"],
        },
        "clippings": {
            "stats": clippings_data["stats"],
            "clippings": clippings_data["clippings"],
        },
        "telemetry": {
            "aggregate": telemetry_data.get("aggregate"),
            "total_books_with_events": len(telemetry_data.get("books", {})),
        },
        "books": all_books,
    }

    # Save to persistent archive in CACHE
    archive_file = os.path.join(CACHE, "archive.json")
    try:
        with open(archive_file, "w", encoding="utf-8") as f:
            json.dump({"books": all_books}, f, ensure_ascii=False, indent=1)
    except Exception as e:
        print("warning: failed to write %s: %s" % (archive_file, e))

    with open(os.path.join(WEB, "library.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)

    print("built library.json: %d books (%d active, %d archived), %d with reading data, %.1f h, %d words, %d vocab words, %d clippings (%d unmatched)"
          % (totals["books"], totals["on_device_books"], totals["archived_books"], totals["with_sidecar"],
             totals["hours"], totals["words"], totals["vocabulary_words"], totals["clippings_count"], unmatched_clippings))


# --------------------------------------------------------------------------- #
#  Serve
# --------------------------------------------------------------------------- #
class Handler(SimpleHTTPRequestHandler):
    sync_mode = ("ssh", None)  # (mode, local_path)


    def __init__(self, *a, **k):
        super().__init__(*a, directory=WEB, **k)

    def log_message(self, *a):
        pass

    def end_headers(self):
        # never cache HTML/JS/JSON so edits + rebuilds show on a plain refresh
        self.send_header("Cache-Control", "no-store, max-age=0")
        super().end_headers()

    def do_GET(self):
        # Allow serving thumbnails from THUMBNAILS_CACHE
        if self.path.startswith("/thumbnails/"):
            thumb_name = posixpath.basename(self.path.split("?")[0])
            thumb_file = os.path.join(THUMBNAILS_CACHE, thumb_name)
            if os.path.isfile(thumb_file):
                try:
                    with open(thumb_file, "rb") as f:
                        data = f.read()
                    self.send_response(200)
                    self.send_header("Content-Type", "image/jpeg")
                    self.send_header("Content-Length", str(len(data)))
                    self.send_header("Cache-Control", "public, max-age=86400")
                    self.end_headers()
                    self.wfile.write(data)
                    return
                except OSError:
                    pass
        super().do_GET()

    def do_POST(self):
        if self.path.rstrip("/") == "/api/refresh":
            try:
                mode, local = Handler.sync_mode
                if mode == "ssh":
                    sync_ssh()
                elif mode == "local" and local:
                    sync_local(local)
                build()
                self._json({"ok": True})
            except Exception as e:
                self._json({"ok": False, "error": str(e)}, 500)
        else:
            self.send_error(404)

    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def serve(port=8742):
    os.chdir(WEB)
    httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    url = "http://127.0.0.1:%d/" % port
    print("serving dashboard at %s  (Ctrl-C to stop)" % url)
    try:
        webbrowser.open(url)
    except Exception:
        pass
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")


# --------------------------------------------------------------------------- #
def main():
    ap = argparse.ArgumentParser(description="Kindle Reader Dashboard")
    ap.add_argument("cmd", choices=["serve", "sync", "build"], nargs="?", default="serve")
    ap.add_argument("--local", metavar="DOCS_DIR",
                    help="read sidecars from a local/USB documents folder instead of SSH")
    ap.add_argument("--no-sync", action="store_true", help="skip syncing, reuse cache")
    ap.add_argument("--port", type=int, default=8742)
    args = ap.parse_args()

    mode = ("local", args.local) if args.local else ("ssh", None)
    Handler.sync_mode = mode

    if args.cmd == "sync":
        sync_local(args.local) if args.local else sync_ssh()
        return
    if args.cmd == "build":
        build()
        return
    # serve
    if not args.no_sync:
        try:
            sync_local(args.local) if args.local else sync_ssh()
        except Exception as e:
            print("sync failed (%s) - serving existing cache" % e)
    build()
    serve(args.port)


if __name__ == "__main__":
    main()
