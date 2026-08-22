#!/usr/bin/env python
"""The toolbar action: Import reading stats / Open dashboard / Configure."""
import os
import shutil
import subprocess
import sys
import tempfile

from calibre.gui2 import error_dialog, info_dialog
from calibre.gui2.actions import InterfaceAction
from calibre.gui2.threaded_jobs import ThreadedJob

try:
    get_icons
except NameError:
    def get_icons(name, *args, **kwargs):
        try:
            from qt.core import QIcon
            return QIcon()
        except Exception:
            return None

try:
    from calibre_plugins.kindle_reading.config import prefs
except (ImportError, ModuleNotFoundError):
    from config import prefs

DBG_LOG = os.path.join(tempfile.gettempdir(), "kindle_reading_debug.log")
_DEBUG = bool(os.environ.get("KINDLE_READING_DEBUG"))


def _dbg(msg):
    if not _DEBUG:
        return
    try:
        import time
        with open(DBG_LOG, "a", encoding="utf-8") as f:
            f.write("%.3f  %s\n" % (time.time(), msg))
    except Exception:  # noqa
        pass


class KindleReadingAction(InterfaceAction):

    name = "Kindle Reading Dashboard"
    action_spec = ("Kindle Reading", "reader.png",
                   "Import Kindle reading metadata into custom columns", None)
    action_type = "current"

    def genesis(self):
        from qt.core import QMenu
        icon = get_icons("images/reader.png", "Kindle Reading")
        if icon is not None and not icon.isNull():
            self.qaction.setIcon(icon)
        m = self.qaction.menu()
        if m is None:
            m = QMenu(self.gui)
            self.qaction.setMenu(m)
        self.menu = m
        m.clear()
        m.addAction("Import reading stats (all books)",
                    lambda: self.import_stats())
        m.addAction("Refresh selected book(s)", self.refresh_selected)
        m.addAction("Show stats in Book Details (device + library)",
                    self.enable_book_details)
        m.addAction("Open web dashboard", self.open_dashboard)
        m.addSeparator()
        m.addAction("Configure…", self.show_config)
        self.qaction.triggered.connect(lambda checked=False: self.import_stats())
        self._install_device_hook()
        _dbg("genesis done")

    # ---------------------------------------------- auto-import on connect
    def _install_device_hook(self):
        """Wrap device detection for optional auto-import on connect."""
        try:
            orig = self.gui.device_detected

            def wrapped(connected, device_kind, _orig=orig, _self=self):
                _orig(connected, device_kind)
                try:
                    if connected and prefs["auto_on_connect"]:
                        _dbg("device_detected: connected, auto-import scheduled")
                        from qt.core import QTimer
                        QTimer.singleShot(
                            4000, lambda: _self.import_stats(silent=True))
                except Exception as e:  # noqa
                    _dbg("device hook error %r" % e)

            self.gui.device_detected = wrapped
        except Exception as e:  # noqa
            _dbg("install_device_hook failed %r" % e)

    # ---------------------------------------------------------------- config
    def show_config(self):
        _dbg("show_config: enter")
        self.interface_action_base_plugin.do_user_config(self.gui)
        _dbg("show_config: dialog closed")

    # ------------------------------------------------- show in Book Details
    def enable_book_details(self):
        _dbg("enable_book_details: enter")
        from calibre.gui2 import gprefs
        try:
            from calibre_plugins.kindle_reading.config import enabled_columns
        except (ImportError, ModuleNotFoundError):
            from config import enabled_columns
        db = self.gui.current_db.new_api
        custom = set(db.field_metadata.custom_field_keys())
        wanted = [c for c in enabled_columns() if c in custom]
        if not wanted:
            return error_dialog(
                self.gui, "No columns",
                "Create and import the columns first (Configure → Create "
                "missing columns, then Import reading stats).", show=True)

        fields = gprefs.get("book_display_fields", None)
        if not fields:
            return info_dialog(
                self.gui, "Already visible",
                "Book Details shows all custom columns by default, so the "
                "reading stats already appear there.\n\n"
                "Calibre does not allow custom columns as grid columns in the "
                "device list itself; the details panel is the supported place.",
                show=True)
        fields = [(f, bool(v)) for (f, v) in fields]
        have = {f for f, _ in fields}
        fields = [(f, True if f in wanted else v) for (f, v) in fields]
        for w in wanted:
            if w not in have:
                fields.append((w, True))
        gprefs["book_display_fields"] = fields
        try:
            self.gui.book_details.refresh()
        except Exception:  # noqa
            pass
        info_dialog(
            self.gui, "Book Details updated",
            "Reading columns enabled in the Book Details panel.",
            show=True)

    # --------------------------------------------------------- refresh subset
    def refresh_selected(self):
        ids = []
        try:
            ids = list(self.gui.library_view.get_selected_ids())
        except Exception:  # noqa
            pass
        if not ids:
            return error_dialog(self.gui, "No selection",
                                "Select one or more books in the library first.",
                                show=True)
        self.import_stats(restrict_ids=set(ids))

    # --------------------------------------------------------- import stats
    def import_stats(self, restrict_ids=None, silent=False):
        _dbg("import_stats: enter (restrict=%s silent=%s)"
             % (None if restrict_ids is None else len(restrict_ids), silent))
        cfg = {k: prefs[k] for k in (
            "ssh_host", "ssh_user", "ssh_password", "ssh_key")}
        job = ThreadedJob(
            "kindle_reading_import",
            "Importing Kindle reading metadata",
            self._do_import, (cfg,), {},
            self._import_done)
        job.kr_restrict = restrict_ids
        job.kr_silent = bool(silent)
        _dbg("import_stats: submitting job")
        self.gui.job_manager.run_threaded_job(job)
        _dbg("import_stats: job submitted (returning to event loop)")
        self.gui.status_bar.show_message("Importing Kindle reading metadata…", 3000)

    def _do_import(self, cfg, notifications=None, abort=None, log=None):
        """Runs in a worker thread: sync + decode over SSH."""
        _dbg("_do_import: worker start")
        try:
            from calibre_plugins.kindle_reading import engine
        except (ImportError, ModuleNotFoundError):
            import engine
        cache = tempfile.mkdtemp(prefix="kindle_reading_")

        def progress(i, n):
            if notifications is not None and n:
                notifications.put((i / float(n), "synced %d/%d" % (i, n)))

        try:
            books, used = engine.collect(cache, cfg, progress)
        finally:
            shutil.rmtree(cache, ignore_errors=True)
        _dbg("_do_import: worker done (%d books, via %s)" % (len(books), used))
        return {"books": books, "source": used}

    def _import_done(self, job):
        _dbg("_import_done: callback start (failed=%s)" % job.failed)
        silent = bool(getattr(job, "kr_silent", False))
        restrict = getattr(job, "kr_restrict", None)
        try:
            if job.failed:
                msg = str(getattr(job, "exception", "") or "Import failed.")
                det = getattr(job, "traceback", "") or ""
                _dbg("_import_done: failed: %s" % msg[:80])
                if not silent:
                    error_dialog(self.gui, "Kindle reading import",
                                 msg, det_msg=det, show=True)
                else:
                    self.gui.status_bar.show_message("Kindle import: " + msg, 6000)
                return
            result = job.result or {}
            books = [b for b in result.get("books", []) if b.get("has_data")]
            used = result.get("source", "ssh")
            matched, updated, annots_synced = self._write_columns(books, restrict_ids=restrict)
            _dbg("_import_done: wrote columns matched=%d updated=%d annots=%d"
                 % (matched, updated, annots_synced))
            extra = (", %d highlights synced" % annots_synced) if annots_synced else ""
            self.gui.status_bar.show_message(
                "Kindle import: %d books, matched %d, updated %d values%s (source: %s)"
                % (len(books), matched, updated, extra, used), 10000)
            _dbg("_import_done: status message shown (done)")
        except Exception as e:  # noqa
            import traceback
            _dbg("_import_done: EXCEPTION %r\n%s" % (e, traceback.format_exc()))

    # ------------------------------------------------------- write to library
    def _sync_annotations_for_book(self, db, bid, clippings):
        if not clippings or not hasattr(db, "set_annotations_for_book"):
            return 0
        fmts = db.formats(bid)
        fmt = fmts[0].upper() if fmts else "EPUB"
        import uuid, time
        seen = set()
        annots_tuples = []
        for c in clippings:
            text = (c.get("text") or "").strip()
            ctype = c.get("type") or "highlight"
            # Bookmarks carry no text and are positions only; exclude empty bookmarks
            if ctype == "bookmark" and not text:
                continue
            if not text and ctype != "note":
                continue
            loc = c.get("location") or (str(c["page"]) if c.get("page") else "")
            key = (ctype, loc, text)
            if key in seen:
                continue
            seen.add(key)

            added_at = c.get("added_at") or ""
            annot_obj = {
                "uuid": str(uuid.uuid5(uuid.NAMESPACE_URL, f"kindle://{bid}/{loc}/{text}")),
                "type": "highlight" if ctype != "note" else "note",
                "highlighted_text": text if ctype != "note" else "",
                "notes": text if ctype == "note" else "",
                "timestamp": added_at,
                "pos_type": "kindle_location",
                "pos": loc,
            }
            annots_tuples.append((annot_obj, time.time()))

        if not annots_tuples:
            return 0
        try:
            db.set_annotations_for_book(bid, fmt, annots_tuples, "kindle")
            return len(annots_tuples)
        except Exception as e:
            _dbg("_sync_annotations_for_book failed for bid %s: %r" % (bid, e))
            return 0

    def _write_columns(self, books, restrict_ids=None):
        try:
            from calibre_plugins.kindle_reading.config import enabled_columns
        except (ImportError, ModuleNotFoundError):
            from config import enabled_columns
        db = self.gui.current_db.new_api
        custom = set(db.field_metadata.custom_field_keys())
        colmap = {col: key for col, key in enabled_columns().items()
                  if col in custom}

        if not colmap:
            if not getattr(self, "_silent_write", False):
                error_dialog(self.gui, "No columns",
                             "No enabled custom columns exist yet. Use "
                             "Configure → tick fields → Create missing columns.",
                             show=True)
            return 0, 0, 0

        # --- build match indexes over the Calibre library ---
        by_asin, by_title = {}, {}
        for bid in db.all_book_ids():
            ids = db.field_for("identifiers", bid) or {}
            for k, v in ids.items():
                if k in ("amazon", "mobi-asin") or k.startswith("amazon_"):
                    by_asin[str(v)] = bid
            t = db.field_for("title", bid) or ""
            nt = _norm(t)
            if nt:
                by_title.setdefault(nt, bid)

        match_title = bool(prefs.get("match_by_title", True))
        sync_annots = bool(prefs.get("sync_annotations", True))

        changes = {lookup: {} for lookup in colmap}
        matched = 0
        annots_synced = 0
        matched_bids = set()
        on_device_bids = set()

        for b in books:
            bid = None
            if b.get("asin") and str(b["asin"]) in by_asin:
                bid = by_asin[str(b["asin"])]
            elif b.get("guid") and str(b["guid"]) in by_asin:
                bid = by_asin[str(b["guid"])]
            elif match_title and b.get("norm_title") and b["norm_title"] in by_title:
                bid = by_title[b["norm_title"]]
            if bid is None:
                continue
            if restrict_ids is not None and bid not in restrict_ids:
                continue
            matched += 1
            matched_bids.add(bid)
            if b.get("on_device"):
                on_device_bids.add(bid)

            for lookup, field in colmap.items():
                val = b.get(field)
                if val is not None:
                    # Do not overwrite read status with 'unread' if book has no reading stats
                    if field == "status" and val == "unread" and not (b.get("hours") or b.get("progress")):
                        continue
                    changes[lookup][bid] = val

            if sync_annots and b.get("clippings_list"):
                annots_synced += self._sync_annotations_for_book(db, bid, b["clippings_list"])

        # Check for status column: if a book in Calibre is 'reading' (or not finished)
        # but is not on the Kindle, transition it to 'abandoned'
        status_col = None
        for lookup, field in colmap.items():
            if field == "status":
                status_col = lookup
                break

        if status_col:
            candidate_bids = restrict_ids if restrict_ids is not None else db.all_book_ids()
            for bid in candidate_bids:
                if bid in on_device_bids:
                    continue
                current_in_changes = changes[status_col].get(bid)
                if current_in_changes == "reading":
                    changes[status_col][bid] = "abandoned"
                elif current_in_changes is None:
                    existing_status = db.field_for(status_col, bid)
                    if isinstance(existing_status, str) and existing_status.strip().lower() == "reading":
                        changes[status_col][bid] = "abandoned"
                        if bid not in matched_bids:
                            matched += 1
                            matched_bids.add(bid)

        updated = 0
        changed_ids = set()
        for lookup, mp in changes.items():
            if not mp:
                continue
            try:
                db.set_field(lookup, mp)
                updated += len(mp)
                changed_ids.update(mp)
            except Exception as e:  # noqa
                _dbg("_write_columns: set_field %s failed %r" % (lookup, e))

        if changed_ids:
            _dbg("_write_columns: before refresh_ids (%d)" % len(changed_ids))
            try:
                self.gui.library_view.model().refresh_ids(list(changed_ids))
            except Exception as e:  # noqa
                _dbg("_write_columns: refresh_ids EXC %r" % e)
            _dbg("_write_columns: after refresh_ids")
        return matched, updated, annots_synced

    # --------------------------------------------------------- web dashboard
    def open_dashboard(self):
        _dbg("open_dashboard: enter")
        path = prefs["dashboard_py"]
        if not path or not os.path.exists(path):
            return error_dialog(
                self.gui, "dashboard.py not set",
                "Set the path to reader-dashboard/dashboard.py in Configure.",
                show=True)
        py = _find_python()
        if not py:
            return error_dialog(self.gui, "Python not found",
                                "Could not find a system python to run the "
                                "dashboard. Install Python 3.", show=True)
        try:
            try:
                from calibre_plugins.kindle_reading.engine import _no_window_kwargs
            except (ImportError, ModuleNotFoundError):
                from engine import _no_window_kwargs
            cwd = os.path.dirname(os.path.abspath(path))
            subprocess.Popen([py, path, "serve"], cwd=cwd, **_no_window_kwargs())
            self.gui.status_bar.show_message(
                "Launching dashboard… a browser tab will open.", 5000)
        except Exception as e:  # noqa
            error_dialog(self.gui, "Launch failed", str(e), show=True)


def _norm(s):
    return "".join(ch for ch in (s or "").lower() if ch.isalnum())


def _find_python():
    for c in ("python3", "python"):
        if shutil.which(c):
            return shutil.which(c)
    return sys.executable if not sys.executable.lower().endswith("calibre.exe") else None
