#!/usr/bin/env python
"""
Data layer: pull Kindle on-device reading metadata over SSH (usbnet), decode
KRDS sidecars — AZW3 `.azw3f`/`.azw3r`, KFX `.yjf`/`.yjr`, MOBI `.mbs`/`.mbp1`
(+ cc.db, fmcache.db, vocab.db, My Clippings.txt) — and return a normalised
per-book list ready to map onto Calibre books.

Self-contained: only Python standard library + bundled parsers.
SSH uses paramiko when importable, otherwise shells out to the system `ssh`.
"""
import datetime
import json
import logging
import os
import posixpath
import sqlite3
import subprocess
import sys

try:
    from calibre_plugins.kindle_reading import krds
    from calibre_plugins.kindle_reading.vocab import load_vocabulary
    from calibre_plugins.kindle_reading.clippings import parse_clippings
    from calibre_plugins.kindle_reading.timer_stats import compute_timer_stats
except (ImportError, ModuleNotFoundError):
    import krds
    from vocab import load_vocabulary
    from clippings import parse_clippings
    from timer_stats import compute_timer_stats

_log = logging.getLogger("kindle_reading.krds")
_log.setLevel(logging.CRITICAL)
_log.addHandler(logging.NullHandler())
_log.propagate = False

REMOTE_DOCS = "/mnt/us/documents"
REMOTE_CCDB = "/var/local/cc.db"
REMOTE_FMCACHE = "/mnt/us/system/fmcache/fmcache.db"
REMOTE_VOCAB = "/mnt/us/system/vocabulary/vocab.db"
REMOTE_CLIPPINGS = "/mnt/us/documents/My Clippings.txt"

# KRDS sidecar extensions, by container format: AZW3, KFX, legacy MOBI.
METRICS_EXTS = (".azw3f", ".yjf", ".mbs")
READER_EXTS = (".azw3r", ".yjr", ".mbp1")
SIDECAR_EXTS = METRICS_EXTS + READER_EXTS


def _no_window_kwargs():
    """On Windows, keep subprocesses from popping a console window."""
    kw = {}
    if os.name == "nt":
        kw["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
        try:
            si = subprocess.STARTUPINFO()
            si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            kw["startupinfo"] = si
        except Exception:  # noqa
            pass
    return kw


# --------------------------------------------------------------------------- #
#  KRDS decode
# --------------------------------------------------------------------------- #
def decode_sidecar(path):
    try:
        with open(path, "rb") as f:
            data = f.read()
        import contextlib
        import io as _io
        with contextlib.redirect_stdout(_io.StringIO()):
            return krds.KindleReaderDataStore(_log, data).deserialize()
    except Exception as e:  # noqa
        return {"_error": "%s: %s" % (type(e).__name__, e)}


def _jload(s, default=None):
    if not s:
        return default
    try:
        return json.loads(s)
    except Exception:  # noqa
        return default


def _author(row):
    cr = _jload(row.get("j_credits"), [])
    if cr and isinstance(cr, list):
        nm = cr[0].get("name") if isinstance(cr[0], dict) else None
        if isinstance(nm, dict):
            return nm.get("display") or nm.get("collation") or ""
        if isinstance(nm, str):
            return nm
    return row.get("p_credits_0_name_collation") or ""


# ---- page mapping (apnx oPNToPosition: index = printed page) -------------- #
def _apnx(azw3r):
    return (azw3r or {}).get("apnx.key") or None


def _total_pages(azw3r):
    a = _apnx(azw3r)
    if a and isinstance(a.get("oPNToPosition"), list):
        return len(a["oPNToPosition"]) - 1
    return None


def _page_of(azw3r, position):
    a = _apnx(azw3r)
    if not a or not isinstance(a.get("oPNToPosition"), list) or position is None:
        return None
    arr = a["oPNToPosition"]
    lo, hi, ans = 0, len(arr) - 1, 0
    while lo <= hi:
        mid = (lo + hi) // 2
        if arr[mid] <= position:
            ans = mid
            lo = mid + 1
        else:
            hi = mid - 1
    return ans


def _furthest_position(azw3f):
    """fpr = furthest position read (not the last)."""
    for k in ("fpr", "lpr"):
        v = azw3f.get(k)
        if isinstance(v, dict) and v.get("position") is not None:
            try:
                return int(v["position"])
            except (TypeError, ValueError):
                pass
    return None


def _origin_label(origin_type):
    if origin_type == 21:
        return "Kindle Unlimited"
    if origin_type == 0:
        return "Purchased"
    return "Sideloaded" if origin_type is None else "Type %s" % origin_type


# --------------------------------------------------------------------------- #
#  fmcache.db (modern read-state)
# --------------------------------------------------------------------------- #
def load_fmcache(path):
    out = {"read_state": {}}
    if not path or not os.path.exists(path):
        return out
    try:
        con = sqlite3.connect(path)
        cur = con.cursor()
    except sqlite3.Error:
        return out
    latest = {}
    try:
        for rec, ts in cur.execute(
                "SELECT record, created_timestamp FROM records "
                "WHERE schema_name='mar_content_readstate_update_success'"):
            d = json.loads(rec)
            asin = d.get("updated_asin")
            if asin and ts >= latest.get(asin, -1):
                latest[asin] = ts
                out["read_state"][asin] = d.get("read_state")   # READ / UNREAD
    except (sqlite3.Error, ValueError):
        pass
    con.close()
    return out


# --------------------------------------------------------------------------- #
#  SSH transport: paramiko if available, else the system `ssh` binary
# --------------------------------------------------------------------------- #
class SSH(object):
    def __init__(self, host, user, password, key):
        self.host, self.user, self.password, self.key = host, user, password, key
        self._c = None
        self._mode = None
        try:
            import paramiko  # noqa
            self._mode = "paramiko"
        except Exception:  # noqa
            self._mode = "binary"

    # -- paramiko --
    def _connect(self):
        if self._c is not None:
            return
        import paramiko
        c = paramiko.SSHClient()
        c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        kw = {"username": self.user, "timeout": 15, "banner_timeout": 15,
              "auth_timeout": 15}
        if self.key:
            kw["key_filename"] = os.path.expanduser(self.key)
            kw["look_for_keys"] = True
            kw["allow_agent"] = True
        else:
            kw["look_for_keys"] = False
            kw["allow_agent"] = False
        if self.password:
            kw["password"] = self.password
        c.connect(self.host, **kw)
        self._c = c

    def _ssh_args(self):
        a = ["ssh", "-o", "StrictHostKeyChecking=no",
             "-o", "UserKnownHostsFile=" + os.devnull,
             "-o", "ConnectTimeout=15", "-o", "BatchMode=yes"]
        if self.key:
            a += ["-i", os.path.expanduser(self.key)]
        a += ["%s@%s" % (self.user, self.host)]
        return a

    def run_bytes(self, remote_cmd):
        """Run a remote command, return stdout bytes."""
        if self._mode == "paramiko":
            self._connect()
            _in, out, _err = self._c.exec_command(remote_cmd)
            data = out.channel.makefile("rb").read()
            out.channel.recv_exit_status()
            return data
        try:
            p = subprocess.run(self._ssh_args() + [remote_cmd],
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               timeout=60, **_no_window_kwargs())
            return p.stdout
        except subprocess.TimeoutExpired:
            return b""

    def read_file(self, remote):
        q = "'" + remote.replace("'", "'\\''") + "'"
        return self.run_bytes("cat %s" % q)

    def find_sidecars(self):
        find_expr = " -o ".join("-name '*%s'" % ext for ext in SIDECAR_EXTS)
        cmd = "find '%s' \\( %s \\)" % (REMOTE_DOCS, find_expr)
        data = self.run_bytes(cmd)
        return [l for l in data.decode("utf-8", "replace").splitlines()
                if l.strip()]

    def close(self):
        if self._c is not None:
            try:
                self._c.close()
            except Exception:  # noqa
                pass


# --------------------------------------------------------------------------- #
#  Sync into a local cache dir over SSH
# --------------------------------------------------------------------------- #
def ssh_reachable(host, timeout=2.5):
    """Fast TCP probe to verify SSH port availability."""
    import socket
    try:
        s = socket.create_connection((host, 22), timeout=timeout)
        s.close()
        return True
    except OSError:
        return False


def sync_ssh(cache, cfg, progress=lambda *a: None):
    if not ssh_reachable(cfg["ssh_host"]):
        raise RuntimeError(
            "SSH host %s:22 is not reachable. Ensure Kindle usbnet or Wi-Fi SSH "
            "is running and reachable at %s." % (cfg["ssh_host"], cfg["ssh_host"]))
    docs = os.path.join(cache, "documents")
    os.makedirs(docs, exist_ok=True)
    ssh = SSH(cfg["ssh_host"], cfg["ssh_user"], cfg["ssh_password"], cfg["ssh_key"])
    try:
        # 1. Content Catalog (cc.db)
        db = ssh.read_file(REMOTE_CCDB)
        if db:
            with open(os.path.join(cache, "cc.db"), "wb") as f:
                f.write(db)

        # 2. Fast-metrics cache (fmcache.db)
        try:
            fm = ssh.read_file(REMOTE_FMCACHE)
            if fm:
                with open(os.path.join(cache, "fmcache.db"), "wb") as f:
                    f.write(fm)
        except Exception:  # noqa
            pass

        # 3. Vocabulary Builder (vocab.db)
        try:
            vdb = ssh.read_file(REMOTE_VOCAB)
            if vdb:
                with open(os.path.join(cache, "vocab.db"), "wb") as f:
                    f.write(vdb)
        except Exception:  # noqa
            pass

        # 4. Universal Clippings (My Clippings.txt)
        try:
            clip = ssh.read_file(REMOTE_CLIPPINGS)
            if clip:
                with open(os.path.join(docs, "My Clippings.txt"), "wb") as f:
                    f.write(clip)
        except Exception:  # noqa
            pass

        # 5. Sidecars
        files = ssh.find_sidecars()
        for i, remote in enumerate(files, 1):
            rel = posixpath.relpath(remote, REMOTE_DOCS)
            local = os.path.join(docs, *rel.split("/"))
            os.makedirs(os.path.dirname(local), exist_ok=True)
            data = ssh.read_file(remote)
            with open(local, "wb") as f:
                f.write(data)
            progress(i, len(files))
    finally:
        ssh.close()


# --------------------------------------------------------------------------- #
#  Build per-book records
# --------------------------------------------------------------------------- #
def _norm(s):
    return "".join(ch for ch in (s or "").lower() if ch.isalnum())


def _annotations_count(azw3r):
    aco = (azw3r or {}).get("annotation.cache.object")
    if not isinstance(aco, dict):
        return None
    n = 0
    for items in aco.values():
        if isinstance(items, list):
            n += len(items)
    return n or None


def _to_datetime(t):
    """KRDS/epoch timestamp -> aware datetime (best-effort). Accepts ISO string, s or ms."""
    if not t:
        return None
    if isinstance(t, datetime.datetime):
        return t if t.tzinfo else t.replace(tzinfo=datetime.timezone.utc)
    if isinstance(t, str):
        try:
            dt = datetime.datetime.fromisoformat(t.replace("Z", "+00:00"))
            return dt if dt.tzinfo else dt.replace(tzinfo=datetime.timezone.utc)
        except Exception:
            pass
    try:
        t = float(t)
        if t > 1e12:        # milliseconds
            t /= 1000.0
        if t <= 0:
            return None
        return datetime.datetime.fromtimestamp(t, datetime.timezone.utc)
    except Exception:  # noqa
        return None


def _last_read(azw3f, read_status="unread", cc_last_access=None):
    for k in ("lpr", "fpr"):
        v = azw3f.get(k)
        if isinstance(v, dict) and v.get("time"):
            dt = _to_datetime(v["time"])
            if dt:
                return dt
    # Only fall back to cc_last_access if the book was actually read
    if read_status == "read":
        return _to_datetime(cc_last_access)
    return None


def _book_from_sidecars(azw3f, azw3r, title, author, asin, guid, read_status,
                        origin_type, vocab_list, clippings_list,
                        percent_finished=None, cc_last_access=None,
                        on_device=True):
    stats = compute_timer_stats(azw3f.get("timer.model"), azw3f.get("book.info.store"))
    pos = _furthest_position(azw3f)
    pg = _page_of(azw3r, pos)
    tot = _total_pages(azw3r)
    page_str = ("%d/%d" % (pg, tot)) if (pg is not None and tot) else (
        str(pg) if pg is not None else None)

    # Progress determination:
    # 1. Prefer cc.db p_percentFinished (the true current position %, 0-100)
    # 2. Fall back to page fraction from APNX / page map (pg / tot * 100)
    # 3. Fall back to timer.model percent_read (capped at 100%)
    if percent_finished is not None:
        pct = percent_finished
    elif pg is not None and tot:
        pct = (pg / float(tot)) * 100.0
    else:
        raw_pct = stats.get("percent_read")
        pct = min(100.0, raw_pct) if raw_pct is not None else None

    # If progress >= 93.0, status is read
    if pct is not None and pct >= 93.0:
        read_status = "read"

    if read_status == "read" and (pct is None or pct == 0):
        pct = 100.0

    # If book was in reading status but is not on Kindle, mark as abandoned
    if not on_device and read_status == "reading":
        read_status = "abandoned"

    if pct is not None:
        pct = min(100.0, max(0.0, pct))

    wpm_sd = stats.get("wpm_std_dev")

    has_data = bool(
        azw3f.get("timer.model")
        or clippings_list
        or vocab_list
        or read_status in ("read", "reading", "abandoned")
        or (percent_finished is not None and percent_finished > 0)
        or (pct is not None and pct > 0)
        or _annotations_count(azw3r)
    )

    return {
        "title": title,
        "author": author,
        "asin": asin,
        "guid": guid,
        "norm_title": _norm(title),
        "hours": stats.get("hours"),
        "minutes": int(round(stats["minutes"])) if stats.get("minutes") is not None else None,
        "wpm": stats.get("wpm_reading"),
        "wpm_overall": stats.get("wpm_overall"),
        "wpm_std_dev": int(round(wpm_sd)) if wpm_sd is not None else None,
        "progress": int(round(pct)) if pct is not None else None,
        "page": page_str,
        "words": stats.get("words_read"),
        "book_words": stats.get("book_words") or None,
        "annotations": _annotations_count(azw3r),
        "clippings": len(clippings_list) or None,
        "vocab_count": len(vocab_list) or None,
        "origin": _origin_label(origin_type),
        "status": read_status,
        "last_read": _last_read(azw3f, read_status=read_status, cc_last_access=cc_last_access),
        "clippings_list": clippings_list,
        "has_data": has_data,
        "on_device": on_device,
    }


def build_from_ccdb(cache):
    """Build normalized book records from cc.db + fmcache.db + vocab.db + My Clippings.txt."""
    db_path = os.path.join(cache, "cc.db")
    if not os.path.exists(db_path):
        raise RuntimeError("cc.db not found in cache. SSH sync may have failed to retrieve /var/local/cc.db.")

    fm = load_fmcache(os.path.join(cache, "fmcache.db"))
    vocab_data = load_vocabulary(os.path.join(cache, "vocab.db"))
    clippings_data = parse_clippings(os.path.join(cache, "documents", "My Clippings.txt"))

    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row
    cur = con.cursor()
    cols = [d[1] for d in cur.execute("PRAGMA table_info(Entries)")]
    rows = cur.execute("SELECT * FROM Entries WHERE p_type='Entry:Item'").fetchall()
    books = []

    matched_asins = set()
    matched_guids = set()
    matched_norm_titles = set()

    for row in rows:
        r = {k: row[k] for k in cols}
        loc = r.get("p_location") or ""
        azw3f, azw3r = {}, {}
        if loc.startswith("/mnt/us/"):
            base, _ = os.path.splitext(loc[len("/mnt/us/"):])
            sdr = os.path.join(cache, *(base + ".sdr").split("/"))
            if os.path.isdir(sdr):
                for f in os.listdir(sdr):
                    p = os.path.join(sdr, f)
                    if f.endswith(METRICS_EXTS):
                        azw3f = decode_sidecar(p)
                    elif f.endswith(READER_EXTS):
                        azw3r = decode_sidecar(p)

        cde = r.get("p_cdeKey")
        guid = r.get("p_guid")
        title = r.get("p_titles_0_nominal") or ""
        norm_title = _norm(title)

        if cde:
            matched_asins.add(str(cde))
        if guid:
            matched_guids.add(str(guid))
        if norm_title:
            matched_norm_titles.add(norm_title)

        # Match vocabulary lookups by ASIN, GUID, or normalized title
        book_vocab = (vocab_data["by_book"].get(cde)
                      or (vocab_data["by_book"].get(guid) if guid else [])
                      or vocab_data["by_title"].get(norm_title, []))

        # Match clippings by normalized title
        book_clippings = clippings_data["by_title"].get(norm_title, [])

        fm_rs = fm["read_state"].get(cde)
        rstate = r.get("p_readState")
        pct_finished = r.get("p_percentFinished")
        if fm_rs == "READ" or rstate == 2 or (pct_finished is not None and pct_finished >= 93.0):
            status = "read"
        elif fm_rs == "UNREAD":
            status = "unread"
        elif rstate == 1 or (pct_finished is not None and pct_finished > 0.0):
            status = "reading"
        else:
            status = "unread"

        books.append(_book_from_sidecars(
            azw3f, azw3r,
            title, _author(r),
            cde, guid, status,
            r.get("p_originType"),
            book_vocab, book_clippings,
            percent_finished=pct_finished,
            cc_last_access=r.get("p_lastAccess")))

    con.close()

    # Match remaining books from vocab.db (BOOK_INFO) not present in cc.db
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

        if asin:
            matched_asins.add(str(asin))
        if guid:
            matched_guids.add(str(guid))
        if v_norm:
            matched_norm_titles.add(v_norm)

        if book_vocab or book_clippings:
            books.append({
                "title": v_title,
                "author": v_author,
                "asin": asin,
                "guid": guid,
                "norm_title": v_norm,
                "hours": None,
                "minutes": None,
                "wpm": None,
                "wpm_overall": None,
                "wpm_std_dev": None,
                "progress": None,
                "page": None,
                "words": None,
                "book_words": None,
                "annotations": None,
                "clippings": len(book_clippings) or None,
                "vocab_count": len(book_vocab) or None,
                "origin": "Archived / Clippings",
                "status": "unread",
                "last_read": None,
                "clippings_list": book_clippings,
                "has_data": bool(book_clippings or book_vocab),
                "on_device": False,
            })

    # Match remaining clippings from My Clippings.txt not present in cc.db or vocab.db
    for norm_title, clip_list in clippings_data.get("by_title", {}).items():
        if norm_title in matched_norm_titles:
            continue
        matched_norm_titles.add(norm_title)
        first_clip = clip_list[0] if clip_list else {}
        title = first_clip.get("title") or norm_title
        author = first_clip.get("author") or ""
        book_vocab = vocab_data["by_title"].get(norm_title, [])

        books.append({
            "title": title,
            "author": author,
            "asin": None,
            "guid": None,
            "norm_title": norm_title,
            "hours": None,
            "minutes": None,
            "wpm": None,
            "wpm_overall": None,
            "wpm_std_dev": None,
            "progress": None,
            "page": None,
            "words": None,
            "book_words": None,
            "annotations": None,
            "clippings": len(clip_list) or None,
            "vocab_count": len(book_vocab) or None,
            "origin": "Archived / Clippings",
            "status": "unread",
            "last_read": None,
            "clippings_list": clip_list,
            "has_data": True,
            "on_device": False,
        })

    return books


def collect(cache, cfg, progress=lambda *a: None):
    """Sync via SSH + build normalized records. Returns (books, 'ssh')."""
    sync_ssh(cache, cfg, progress)
    books = build_from_ccdb(cache)
    return books, "ssh"

