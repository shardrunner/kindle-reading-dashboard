import os
import sqlite3
import sys
import tempfile
import zipfile
import pytest

# Add calibre-plugin directory to path for testing
PLUGIN_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "calibre-plugin")
if PLUGIN_DIR not in sys.path:
    sys.path.insert(0, PLUGIN_DIR)

import fields
from fields import FIELDS, FIELD_KEYS, FIELD_LABEL, FIELD_DT, DEFAULT_COL, DEFAULT_ON
from engine import _origin_label, _book_from_sidecars, build_from_ccdb
import build


def test_fields_definitions():
    assert "wpm_std_dev" in FIELD_KEYS
    assert "clippings" in FIELD_KEYS
    assert "vocab_count" in FIELD_KEYS
    assert "origin" in FIELD_KEYS
    assert "hours" in FIELD_KEYS
    assert "status" in FIELD_KEYS

    assert FIELD_DT["wpm_std_dev"] == "int"
    assert FIELD_DT["clippings"] == "int"
    assert FIELD_DT["vocab_count"] == "int"
    assert FIELD_DT["origin"] == "text"
    assert DEFAULT_COL["wpm_std_dev"] == "#kwpmstddev"
    assert DEFAULT_COL["clippings"] == "#kclippings"
    assert DEFAULT_COL["vocab_count"] == "#kvocab"
    assert DEFAULT_COL["origin"] == "#korigin"


def test_origin_label():
    assert _origin_label(0) == "Purchased"
    assert _origin_label(21) == "Kindle Unlimited"
    assert _origin_label(None) == "Sideloaded"
    assert _origin_label(5) == "Type 5"


def test_book_from_sidecars_data_mapping():
    azw3f = {
        "timer.model": {
            "totalTime": 7200000,
            "totalWords": 30000,
            "totalPercent": 0.5,
            "averageCalculator": {
                "normalDistributions": [
                    {"count": 10, "sum": 2500.0, "sumOfSquares": 650000.0}
                ]
            }
        },
        "book.info.store": {
            "numberOfWords": 60000
        }
    }
    azw3r = {
        "annotation.cache.object": {
            "annotation.personal.highlight": [{"pos": 100}, {"pos": 200}]
        }
    }
    vocab_list = [{"word": "test"}]
    clippings_list = [{"text": "A quote", "type": "highlight"}]

    book = _book_from_sidecars(
        azw3f, azw3r,
        "Nineteen Eighty-Four", "George Orwell",
        "B00TEST1", "guid-1", "reading",
        0, vocab_list, clippings_list
    )

    assert book["title"] == "Nineteen Eighty-Four"
    assert book["author"] == "George Orwell"
    assert book["asin"] == "B00TEST1"
    assert book["guid"] == "guid-1"
    assert book["hours"] == 2.0
    assert book["minutes"] == 120
    assert book["words"] == 30000
    assert book["book_words"] == 60000
    assert book["progress"] == 50
    assert book["annotations"] == 2
    assert book["vocab_count"] == 1
    assert book["clippings"] == 1
    assert book["origin"] == "Purchased"
    assert book["status"] == "reading"
    assert book["wpm_std_dev"] is not None
    assert book["has_data"] is True


def test_book_from_sidecars_abandoned_status():
    # When on_device is False and status was reading (i.e. in progress, not finished), status becomes abandoned
    book_abandoned = _book_from_sidecars(
        {}, {}, "Abandoned Book", "Author", "B00ABANDON", "guid-ab",
        "reading", 0, [], [], percent_finished=45.0, on_device=False
    )
    assert book_abandoned["status"] == "abandoned"
    assert book_abandoned["progress"] == 45
    assert book_abandoned["has_data"] is True
    assert book_abandoned["on_device"] is False

    # When on_device is False but status was read, it remains read
    book_read = _book_from_sidecars(
        {}, {}, "Finished Book", "Author", "B00FINISHED", "guid-fin",
        "read", 0, [], [], percent_finished=100.0, on_device=False
    )
    assert book_read["status"] == "read"
    assert book_read["on_device"] is False

    # When on_device is True and status is reading, it remains reading
    book_reading = _book_from_sidecars(
        {}, {}, "Active Book", "Author", "B00ACTIVE", "guid-act",
        "reading", 0, [], [], percent_finished=45.0, on_device=True
    )
    assert book_reading["status"] == "reading"
    assert book_reading["on_device"] is True


def test_build_from_ccdb_integration():
    with tempfile.TemporaryDirectory() as tmpdir:
        # 1. cc.db
        db_path = os.path.join(tmpdir, "cc.db")
        con = sqlite3.connect(db_path)
        cur = con.cursor()
        cur.execute("""
        CREATE TABLE Entries (
            p_uuid TEXT PRIMARY KEY,
            p_type TEXT,
            p_location TEXT,
            p_lastAccess INTEGER,
            p_modificationTime INTEGER,
            p_publicationDate TEXT,
            p_originType INTEGER,
            p_isDRMProtected INTEGER,
            p_diskUsage INTEGER,
            p_contentSize INTEGER,
            p_contentIndexedState INTEGER,
            p_watermark TEXT,
            p_guid TEXT,
            p_mimeType TEXT,
            p_titles_0_nominal TEXT,
            p_credits_0_name_collation TEXT,
            j_credits TEXT,
            p_cdeKey TEXT,
            p_cdeType TEXT,
            p_publisher TEXT,
            p_languages_0 TEXT,
            p_percentFinished REAL,
            p_readState INTEGER,
            p_isArchived INTEGER
        )""")
        cur.execute("""
        INSERT INTO Entries VALUES (
            'uuid-1', 'Entry:Item', '/mnt/us/documents/Test Book.azw3',
            1600000000, 1599000000, '2020-01-01', 21, 0, 1024000, 1000000, 1,
            'watermark-test', 'guid-test', 'application/x-mobipocket-ebook',
            'Test Book', 'Orwell, George', '[{"name":{"display":"George Orwell"}}]',
            'B00TEST1', 'EBOK', 'Penguin', 'en', 75.0, 1, 0
        )""")
        con.commit()
        con.close()

        # 2. vocab.db
        vocab_path = os.path.join(tmpdir, "vocab.db")
        v_con = sqlite3.connect(vocab_path)
        v_cur = v_con.cursor()
        v_cur.execute("CREATE TABLE WORDS (id TEXT, word_key TEXT, word TEXT, stem TEXT, category INTEGER, timestamp INTEGER, profileid TEXT)")
        v_cur.execute("CREATE TABLE LOOKUPS (id TEXT, word_key TEXT, book_key TEXT, dict_key TEXT, pos TEXT, usage TEXT, timestamp INTEGER)")
        v_cur.execute("CREATE TABLE BOOK_INFO (id TEXT, asin TEXT, guid TEXT, lang TEXT, title TEXT, authors TEXT)")
        v_cur.execute("CREATE TABLE DICTS (id TEXT, asin TEXT, langin TEXT, langout TEXT)")
        v_cur.execute("INSERT INTO WORDS VALUES ('en:test', 'en:test', 'test', 'test', 0, 1600000000000, 'default')")
        v_cur.execute("INSERT INTO BOOK_INFO VALUES ('B00TEST1', 'B00TEST1', 'guid-test', 'en', 'Test Book', 'George Orwell')")
        v_cur.execute("INSERT INTO LOOKUPS VALUES ('l1', 'en:test', 'B00TEST1', 'd1', '100', 'This is a test sentence.', 1600000000000)")
        v_con.commit()
        v_con.close()

        # 3. My Clippings.txt
        docs_dir = os.path.join(tmpdir, "documents")
        os.makedirs(docs_dir, exist_ok=True)
        clippings_path = os.path.join(docs_dir, "My Clippings.txt")
        with open(clippings_path, "w", encoding="utf-8") as f:
            f.write("Test Book (George Orwell)\n- Your Highlight on page 10 | location 100-105 | Added on Friday, May 15, 2020\n\nA highlight quote.\n==========\n")

        # 4. fmcache.db
        fm_path = os.path.join(tmpdir, "fmcache.db")
        fm_con = sqlite3.connect(fm_path)
        fm_cur = fm_con.cursor()
        fm_cur.execute("CREATE TABLE records (schema_name TEXT, record TEXT, created_timestamp INTEGER)")
        fm_cur.execute("INSERT INTO records VALUES ('mar_content_readstate_update_success', '{\"updated_asin\":\"B00TEST1\",\"read_state\":\"READ\"}', 1600000000000)")
        fm_con.commit()
        fm_con.close()

        books = build_from_ccdb(tmpdir)
        assert len(books) == 1
        b = books[0]
        assert b["title"] == "Test Book"
        assert b["asin"] == "B00TEST1"
        assert b["status"] == "read"
        assert b["progress"] == 75
        assert b["origin"] == "Kindle Unlimited"
        assert b["vocab_count"] == 1
        assert b["clippings"] == 1
        assert len(b["clippings_list"]) == 1
        assert b["has_data"] is True


def test_book_marked_read_without_stats():
    # Book with no sidecars, no clippings, no vocab, but marked as read
    book = _book_from_sidecars(
        {}, {}, "Clean Book", "Author", "B00CLEAN", "guid-clean",
        "read", 0, [], [], percent_finished=None
    )
    assert book["status"] == "read"
    assert book["progress"] == 100
    assert book["has_data"] is True
    assert book["hours"] is None
    assert book["on_device"] is True


def test_build_from_ccdb_with_deleted_books_and_clippings():
    with tempfile.TemporaryDirectory() as tmpdir:
        # 1. cc.db has only 1 active book (Book A)
        db_path = os.path.join(tmpdir, "cc.db")
        con = sqlite3.connect(db_path)
        cur = con.cursor()
        cur.execute("""
        CREATE TABLE Entries (
            p_uuid TEXT PRIMARY KEY,
            p_type TEXT,
            p_location TEXT,
            p_lastAccess INTEGER,
            p_modificationTime INTEGER,
            p_publicationDate TEXT,
            p_originType INTEGER,
            p_isDRMProtected INTEGER,
            p_diskUsage INTEGER,
            p_contentSize INTEGER,
            p_contentIndexedState INTEGER,
            p_watermark TEXT,
            p_guid TEXT,
            p_mimeType TEXT,
            p_titles_0_nominal TEXT,
            p_credits_0_name_collation TEXT,
            j_credits TEXT,
            p_cdeKey TEXT,
            p_cdeType TEXT,
            p_publisher TEXT,
            p_languages_0 TEXT,
            p_percentFinished REAL,
            p_readState INTEGER,
            p_isArchived INTEGER
        )""")
        cur.execute("""
        INSERT INTO Entries VALUES (
            'uuid-1', 'Entry:Item', '/mnt/us/documents/Active Book.azw3',
            1600000000, 1599000000, '2020-01-01', 0, 0, 1024000, 1000000, 1,
            'watermark-test', 'guid-active', 'application/x-mobipocket-ebook',
            'Active Book', 'Active Author', '[{"name":{"display":"Active Author"}}]',
            'B00ACTIVE', 'EBOK', 'Publisher', 'en', 50.0, 1, 0
        )""")
        con.commit()
        con.close()

        # 2. vocab.db has lookups for Active Book AND Deleted Book V
        vocab_path = os.path.join(tmpdir, "vocab.db")
        v_con = sqlite3.connect(vocab_path)
        v_cur = v_con.cursor()
        v_cur.execute("CREATE TABLE WORDS (id TEXT, word_key TEXT, word TEXT, stem TEXT, category INTEGER, timestamp INTEGER, profileid TEXT)")
        v_cur.execute("CREATE TABLE LOOKUPS (id TEXT, word_key TEXT, book_key TEXT, dict_key TEXT, pos TEXT, usage TEXT, timestamp INTEGER)")
        v_cur.execute("CREATE TABLE BOOK_INFO (id TEXT, asin TEXT, guid TEXT, lang TEXT, title TEXT, authors TEXT)")
        v_cur.execute("CREATE TABLE DICTS (id TEXT, asin TEXT, langin TEXT, langout TEXT)")
        v_cur.execute("INSERT INTO WORDS VALUES ('en:word1', 'en:word1', 'word1', 'word1', 0, 1600000000000, 'default')")
        v_cur.execute("INSERT INTO BOOK_INFO VALUES ('B00ACTIVE', 'B00ACTIVE', 'guid-active', 'en', 'Active Book', 'Active Author')")
        v_cur.execute("INSERT INTO BOOK_INFO VALUES ('B00DELETED', 'B00DELETED', 'guid-deleted', 'en', 'Deleted Vocab Book', 'Vocab Author')")
        v_cur.execute("INSERT INTO LOOKUPS VALUES ('l1', 'en:word1', 'B00ACTIVE', 'd1', '100', 'Usage in active book.', 1600000000000)")
        v_cur.execute("INSERT INTO LOOKUPS VALUES ('l2', 'en:word1', 'B00DELETED', 'd1', '200', 'Usage in deleted book.', 1600000000000)")
        v_con.commit()
        v_con.close()

        # 3. My Clippings.txt has highlights for Active Book AND Deleted Book C
        docs_dir = os.path.join(tmpdir, "documents")
        os.makedirs(docs_dir, exist_ok=True)
        clippings_path = os.path.join(docs_dir, "My Clippings.txt")
        with open(clippings_path, "w", encoding="utf-8") as f:
            f.write(
                "Active Book (Active Author)\n- Your Highlight on page 10 | location 100 | Added on Friday, May 15, 2020\n\nActive quote.\n==========\n"
                "Deleted Clippings Book (Clippings Author)\n- Your Highlight on page 20 | location 200 | Added on Friday, May 15, 2020\n\nDeleted book quote.\n==========\n"
            )

        books = build_from_ccdb(tmpdir)
        # Should have 3 books: Active Book, Deleted Vocab Book, Deleted Clippings Book
        assert len(books) == 3

        by_title = {b["title"]: b for b in books}
        assert "Active Book" in by_title
        assert "Deleted Vocab Book" in by_title
        assert "Deleted Clippings Book" in by_title

        b_active = by_title["Active Book"]
        assert b_active["on_device"] is True
        assert b_active["clippings"] == 1
        assert b_active["vocab_count"] == 1

        b_vocab = by_title["Deleted Vocab Book"]
        assert b_vocab["on_device"] is False
        assert b_vocab["asin"] == "B00DELETED"
        assert b_vocab["author"] == "Vocab Author"
        assert b_vocab["vocab_count"] == 1
        assert b_vocab["has_data"] is True

        b_clip = by_title["Deleted Clippings Book"]
        assert b_clip["on_device"] is False
        assert b_clip["author"] == "Clippings Author"
        assert b_clip["clippings"] == 1
        assert len(b_clip["clippings_list"]) == 1
        assert b_clip["has_data"] is True



def test_build_plugin_zip():
    build.main()
    zip_path = os.path.join(PLUGIN_DIR, "kindle_reading_dashboard.zip")
    assert os.path.exists(zip_path)
    with zipfile.ZipFile(zip_path, "r") as z:
        names = z.namelist()
        assert "__init__.py" in names
        assert "plugin-import-name-kindle_reading.txt" in names
        assert "engine.py" in names
        assert "fields.py" in names
        assert "config.py" in names
        assert "ui.py" in names
        assert "vocab.py" in names
        assert "clippings.py" in names
        assert "timer_stats.py" in names
        assert "krds.py" in names
        assert "images/reader.png" in names


def test_ui_module_import_and_action_spec(monkeypatch):
    import shutil
    import subprocess
    from unittest.mock import MagicMock

    # 1. Pure Python mocked import test
    mock_calibre = MagicMock()
    mock_calibre.__path__ = []
    mock_calibre_gui2 = MagicMock()
    mock_calibre_gui2.__path__ = []
    mock_calibre_gui2_actions = MagicMock()
    mock_calibre_gui2_actions.InterfaceAction = type("InterfaceAction", (), {})
    mock_calibre_gui2_threaded = MagicMock()
    mock_calibre_utils = MagicMock()
    mock_calibre_utils.__path__ = []
    mock_calibre_utils_config = MagicMock()
    mock_qt = MagicMock()
    mock_qt.__path__ = []

    # Specifically ensure get_icons is NOT in calibre.gui2
    del mock_calibre_gui2.get_icons

    monkeypatch.setitem(sys.modules, "calibre", mock_calibre)
    monkeypatch.setitem(sys.modules, "calibre.gui2", mock_calibre_gui2)
    monkeypatch.setitem(sys.modules, "calibre.gui2.actions", mock_calibre_gui2_actions)
    monkeypatch.setitem(sys.modules, "calibre.gui2.threaded_jobs", mock_calibre_gui2_threaded)
    monkeypatch.setitem(sys.modules, "calibre.utils", mock_calibre_utils)
    monkeypatch.setitem(sys.modules, "calibre.utils.config", mock_calibre_utils_config)
    monkeypatch.setitem(sys.modules, "qt", mock_qt)
    monkeypatch.setitem(sys.modules, "qt.core", mock_qt)

    # Reload or import ui
    if "ui" in sys.modules:
        del sys.modules["ui"]
    import ui
    assert hasattr(ui, "KindleReadingAction")
    assert ui.KindleReadingAction.action_spec[0] == "Kindle Reading"

    # 2. If calibre-debug is available on the system, run verification through real calibre
    if shutil.which("calibre-debug"):
        build.main()
        zip_path = os.path.join(PLUGIN_DIR, "kindle_reading_dashboard.zip")
        clean_env = dict(os.environ)
        clean_env.pop("VIRTUAL_ENV", None)
        clean_env.pop("PYTHONPATH", None)
        clean_env.pop("PYTHONHOME", None)
        clean_paths = [p for p in clean_env.get("PATH", "").split(":") if ".venv" not in p]
        clean_env["PATH"] = ":".join(clean_paths)
        cmd = [
            "calibre-debug", "-c",
            f"""
import sys
from calibre.gui2.actions import InterfaceAction
sys.path.insert(0, '{zip_path}')
import ui
assert issubclass(ui.KindleReadingAction, InterfaceAction)
assert ui.KindleReadingAction.action_spec[0] == 'Kindle Reading'
print('Verified KindleReadingAction loaded successfully')
"""
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, env=clean_env)
        assert res.returncode == 0, f"calibre-debug failed: {res.stderr}\n{res.stdout}"


def test_write_columns_abandoned_status(monkeypatch):
    from unittest.mock import MagicMock
    mock_calibre = MagicMock()
    mock_calibre.__path__ = []
    mock_calibre_gui2 = MagicMock()
    mock_calibre_gui2.__path__ = []
    mock_calibre_gui2_actions = MagicMock()
    mock_calibre_gui2_actions.InterfaceAction = type("InterfaceAction", (), {})
    mock_calibre_gui2_threaded = MagicMock()
    mock_calibre_utils = MagicMock()
    mock_calibre_utils.__path__ = []
    mock_calibre_utils_config = MagicMock()
    mock_qt = MagicMock()
    mock_qt.__path__ = []

    del mock_calibre_gui2.get_icons

    monkeypatch.setitem(sys.modules, "calibre", mock_calibre)
    monkeypatch.setitem(sys.modules, "calibre.gui2", mock_calibre_gui2)
    monkeypatch.setitem(sys.modules, "calibre.gui2.actions", mock_calibre_gui2_actions)
    monkeypatch.setitem(sys.modules, "calibre.gui2.threaded_jobs", mock_calibre_gui2_threaded)
    monkeypatch.setitem(sys.modules, "calibre.utils", mock_calibre_utils)
    monkeypatch.setitem(sys.modules, "calibre.utils.config", mock_calibre_utils_config)
    monkeypatch.setitem(sys.modules, "qt", mock_qt)
    monkeypatch.setitem(sys.modules, "qt.core", mock_qt)

    if "ui" in sys.modules:
        del sys.modules["ui"]
    import ui

    # Setup mock Calibre DB
    # Book 1: on Kindle, reading
    # Book 2: in Calibre (status='reading'), NOT on Kindle -> should become 'abandoned'
    # Book 3: in Calibre (status='read'), NOT on Kindle -> should stay 'read'
    # Book 4: in Calibre (status='unread'), NOT on Kindle -> should stay 'unread'
    # Book 5: in Calibre (status='abandoned'), on Kindle with reading -> should become 'reading'
    written_fields = {}

    class MockDB:
        def __init__(self):
            self.field_metadata = MagicMock()
            self.field_metadata.custom_field_keys.return_value = ["#kreadstatus", "#kprogress"]
            self.books = {
                1: {"identifiers": {"amazon": "B00ONKINDLE"}, "title": "Active Reading Book", "#kreadstatus": "reading", "#kprogress": 50},
                2: {"identifiers": {"amazon": "B00DELETED1"}, "title": "Removed Unfinished Book", "#kreadstatus": "reading", "#kprogress": 30},
                3: {"identifiers": {"amazon": "B00FINISHED"}, "title": "Finished Book", "#kreadstatus": "read", "#kprogress": 100},
                4: {"identifiers": {"amazon": "B00UNREAD"}, "title": "Unread Book", "#kreadstatus": "unread", "#kprogress": 0},
                5: {"identifiers": {"amazon": "B00RESUMED"}, "title": "Resumed Book", "#kreadstatus": "abandoned", "#kprogress": 20},
            }

        def all_book_ids(self):
            return list(self.books.keys())

        def field_for(self, name, bid):
            return self.books[bid].get(name)

        def set_field(self, lookup, mp):
            written_fields[lookup] = dict(mp)
            for bid, val in mp.items():
                self.books[bid][lookup] = val

    mock_db = MockDB()
    action = ui.KindleReadingAction()
    action.gui = MagicMock()
    action.gui.current_db.new_api = mock_db

    # Synced books from Kindle
    books_from_kindle = [
        {
            "asin": "B00ONKINDLE",
            "title": "Active Reading Book",
            "norm_title": "activereadingbook",
            "status": "reading",
            "progress": 50,
            "on_device": True,
            "has_data": True,
        },
        {
            "asin": "B00RESUMED",
            "title": "Resumed Book",
            "norm_title": "resumedbook",
            "status": "reading",
            "progress": 25,
            "on_device": True,
            "has_data": True,
        }
    ]

    matched, updated, _ = action._write_columns(books_from_kindle)

    # Verify changes
    status_changes = written_fields.get("#kreadstatus", {})
    # Book 1 (on Kindle, reading) -> 'reading'
    assert status_changes.get(1) == "reading"
    # Book 2 (was 'reading' in Calibre, not on Kindle) -> 'abandoned'
    assert status_changes.get(2) == "abandoned"
    # Book 3 (was 'read' in Calibre, not on Kindle) -> unchanged (not in changes)
    assert 3 not in status_changes
    # Book 4 (was 'unread' in Calibre, not on Kindle) -> unchanged (not in changes)
    assert 4 not in status_changes
    # Book 5 (was 'abandoned', now on Kindle and reading) -> 'reading'
    assert status_changes.get(5) == "reading"

