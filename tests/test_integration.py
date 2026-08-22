import json
import os
import sqlite3
import sys
import tempfile
import pytest
from kindle_reading_dashboard.vocab import load_vocabulary
from kindle_reading_dashboard.clippings import parse_clippings
from kindle_reading_dashboard.xray import parse_xray, parse_phl, parse_end_actions
from kindle_reading_dashboard.timer_stats import compute_timer_stats
from kindle_reading_dashboard.telemetry import parse_fmcache_telemetry


def test_end_to_end_metadata_integration():
    with tempfile.TemporaryDirectory() as tmpdir:
        # Create cc.db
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
        CREATE TABLE Series (
            d_seriesId TEXT,
            d_itemCdeKey TEXT,
            d_itemPosition REAL,
            d_itemPositionLabel TEXT,
            d_itemType TEXT
        )""")
        cur.execute("""
        INSERT INTO Entries VALUES (
            'uuid-1', 'Entry:Item', '/mnt/us/documents/Test Book.azw3',
            1600000000, 1599000000, '2020-01-01', 0, 0, 1024000, 1000000, 1,
            'watermark-test', 'guid-test', 'application/x-mobipocket-ebook',
            'Test Book', 'Orwell, George', '[{"name":{"display":"George Orwell"}}]',
            'B00TEST1', 'EBOK', 'Penguin', 'en', 75.0, 1, 0
        )""")
        con.commit()
        con.close()

        # Create vocab.db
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

        # Create My Clippings.txt
        docs_dir = os.path.join(tmpdir, "documents")
        os.makedirs(docs_dir, exist_ok=True)
        clippings_path = os.path.join(docs_dir, "My Clippings.txt")
        with open(clippings_path, "w", encoding="utf-8") as f:
            f.write("Test Book (George Orwell)\n- Your Highlight on page 10 | location 100-105 | Added on Friday, May 15, 2020\n\nA highlight quote.\n==========\n")

        # Test parsers directly on these files
        vocab = load_vocabulary(vocab_path)
        assert vocab["stats"]["total_words"] == 1
        assert "B00TEST1" in vocab["by_book"]

        clippings = parse_clippings(clippings_path)
        assert clippings["stats"]["total_clippings"] == 1
        assert "testbook" in clippings["by_title"]


def test_dashboard_build_integration(monkeypatch):
    with tempfile.TemporaryDirectory() as tmpdir:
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
        CREATE TABLE Series (
            d_seriesId TEXT,
            d_itemCdeKey TEXT,
            d_itemPosition REAL,
            d_itemPositionLabel TEXT,
            d_itemType TEXT
        )""")
        cur.execute("""
        INSERT INTO Entries VALUES (
            'uuid-1', 'Entry:Item', '/mnt/us/documents/Test Book.azw3',
            1600000000, 1599000000, '2020-01-01', 0, 0, 1024000, 1000000, 1,
            'watermark-test', 'guid-test', 'application/x-mobipocket-ebook',
            'Test Book', 'Orwell, George', '[{"name":{"display":"George Orwell"}}]',
            'B00TEST1', 'EBOK', 'Penguin', 'en', 75.0, 1, 0
        )""")
        con.commit()
        con.close()

        # Import dashboard
        repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        rd_dir = os.path.join(repo_root, "reader-dashboard")
        if rd_dir not in sys.path:
            sys.path.insert(0, rd_dir)
        import dashboard

        web_dir = os.path.join(tmpdir, "web")
        monkeypatch.setattr(dashboard, "CACHE", tmpdir)
        monkeypatch.setattr(dashboard, "DB_PATH", db_path)
        monkeypatch.setattr(dashboard, "FMCACHE_PATH", os.path.join(tmpdir, "fmcache.db"))
        monkeypatch.setattr(dashboard, "VOCAB_PATH", os.path.join(tmpdir, "vocab.db"))
        monkeypatch.setattr(dashboard, "CLIPPINGS_PATH", os.path.join(tmpdir, "clippings.txt"))
        monkeypatch.setattr(dashboard, "THUMBNAILS_CACHE", os.path.join(tmpdir, "thumbnails"))
        monkeypatch.setattr(dashboard, "WEB", web_dir)

        dashboard.build()

        lib_file = os.path.join(web_dir, "library.json")
        assert os.path.isfile(lib_file)
        with open(lib_file, "r", encoding="utf-8") as f:
            data = json.load(f)
        assert data["totals"]["books"] == 1
        assert data["books"][0]["read_status"] == "reading"
        assert data["books"][0]["readState"] == 1
        assert data["books"][0]["percentFinished"] == 75.0
        assert data["books"][0]["on_device"] is True


def test_dashboard_build_persistent_archive_retention(monkeypatch):
    with tempfile.TemporaryDirectory() as tmpdir:
        repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        rd_dir = os.path.join(repo_root, "reader-dashboard")
        if rd_dir not in sys.path:
            sys.path.insert(0, rd_dir)
        import dashboard

        web_dir = os.path.join(tmpdir, "web")
        db_path = os.path.join(tmpdir, "cc.db")
        clippings_path = os.path.join(tmpdir, "My Clippings.txt")
        vocab_path = os.path.join(tmpdir, "vocab.db")
        fmcache_path = os.path.join(tmpdir, "fmcache.db")

        monkeypatch.setattr(dashboard, "CACHE", tmpdir)
        monkeypatch.setattr(dashboard, "DB_PATH", db_path)
        monkeypatch.setattr(dashboard, "FMCACHE_PATH", fmcache_path)
        monkeypatch.setattr(dashboard, "VOCAB_PATH", vocab_path)
        monkeypatch.setattr(dashboard, "CLIPPINGS_PATH", clippings_path)
        monkeypatch.setattr(dashboard, "THUMBNAILS_CACHE", os.path.join(tmpdir, "thumbnails"))
        monkeypatch.setattr(dashboard, "WEB", web_dir)

        # -------------------------------------------------------------
        # Step 1: Initial state with 2 books in cc.db (Book A and Book B)
        # -------------------------------------------------------------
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
        cur.execute("CREATE TABLE Series (d_seriesId TEXT, d_itemCdeKey TEXT, d_itemPosition REAL, d_itemPositionLabel TEXT, d_itemType TEXT)")
        cur.execute("""
        INSERT INTO Entries VALUES (
            'uuid-1', 'Entry:Item', '/mnt/us/documents/Book1.azw3',
            1600000000, 1599000000, '2020-01-01', 0, 0, 1024000, 1000000, 1,
            'w1', 'guid-1', 'application/x-mobipocket-ebook',
            'Book One', 'Author One', '[{"name":{"display":"Author One"}}]',
            'B00BOOK1', 'EBOK', 'Pub1', 'en', 100.0, 2, 0
        )""")
        cur.execute("""
        INSERT INTO Entries VALUES (
            'uuid-2', 'Entry:Item', '/mnt/us/documents/Book2.azw3',
            1600005000, 1599005000, '2020-01-01', 0, 0, 1024000, 1000000, 1,
            'w2', 'guid-2', 'application/x-mobipocket-ebook',
            'Book Two', 'Author Two', '[{"name":{"display":"Author Two"}}]',
            'B00BOOK2', 'EBOK', 'Pub2', 'en', 50.0, 1, 0
        )""")
        con.commit()
        con.close()

        # Build 1
        dashboard.build()

        with open(os.path.join(web_dir, "library.json"), "r", encoding="utf-8") as f:
            d1 = json.load(f)
        assert d1["totals"]["books"] == 2
        assert d1["totals"]["on_device_books"] == 2

        # -------------------------------------------------------------
        # Step 2: Book Two is deleted from cc.db on Kindle.
        # But My Clippings.txt contains highlights for Book Two and Book Three!
        # -------------------------------------------------------------
        con = sqlite3.connect(db_path)
        cur = con.cursor()
        cur.execute("DELETE FROM Entries WHERE p_cdeKey='B00BOOK2'")
        con.commit()
        con.close()

        with open(clippings_path, "w", encoding="utf-8") as f:
            f.write(
                "Book Two (Author Two)\n- Your Highlight on page 50 | location 500 | Added on Friday, May 15, 2020\n\nHighlight from deleted Book Two\n==========\n"
                "Book Three (Author Three)\n- Your Highlight on page 10 | location 100 | Added on Friday, May 15, 2020\n\nHighlight from Book Three\n==========\n"
            )

        # Build 2 (resync simulation)
        dashboard.build()

        with open(os.path.join(web_dir, "library.json"), "r", encoding="utf-8") as f:
            d2 = json.load(f)

        # Totals must retain deleted books
        assert d2["totals"]["books"] == 3  # Book 1 (active) + Book 2 (deleted) + Book 3 (synthetic from clippings)
        assert d2["totals"]["on_device_books"] == 1
        assert d2["totals"]["archived_books"] == 2

        books_by_title = {b["title"]: b for b in d2["books"]}
        assert "Book One" in books_by_title
        assert "Book Two" in books_by_title
        assert "Book Three" in books_by_title

        b1 = books_by_title["Book One"]
        assert b1["on_device"] is True
        assert b1["isArchived"] == 0
        assert b1["cdeKey"] == "B00BOOK1"

        b2 = books_by_title["Book Two"]
        assert b2["on_device"] is False  # Marked as deleted from device
        assert b2["isArchived"] == 0      # Retained cc.db p_isArchived status
        assert b2["cdeKey"] == "B00BOOK2"
        assert b2["author"] == "Author Two"
        assert len(b2["clippings"]) == 1
        assert b2["clippings"][0]["text"] == "Highlight from deleted Book Two"

        b3 = books_by_title["Book Three"]
        assert b3["on_device"] is False
        assert b3["isArchived"] is None  # Synthetic book not from Amazon cc.db
        assert b3["author"] == "Author Three"
        assert len(b3["clippings"]) == 1


def test_dashboard_is_archived_vs_on_device_schema(monkeypatch):
    """Test clear distinction between Amazon Cloud archive state (isArchived) and physical Kindle presence (on_device)."""
    with tempfile.TemporaryDirectory() as tmpdir:
        repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        rd_dir = os.path.join(repo_root, "reader-dashboard")
        if rd_dir not in sys.path:
            sys.path.insert(0, rd_dir)
        import dashboard

        web_dir = os.path.join(tmpdir, "web")
        db_path = os.path.join(tmpdir, "cc.db")
        clippings_path = os.path.join(tmpdir, "My Clippings.txt")
        vocab_path = os.path.join(tmpdir, "vocab.db")
        fmcache_path = os.path.join(tmpdir, "fmcache.db")

        monkeypatch.setattr(dashboard, "CACHE", tmpdir)
        monkeypatch.setattr(dashboard, "DB_PATH", db_path)
        monkeypatch.setattr(dashboard, "FMCACHE_PATH", fmcache_path)
        monkeypatch.setattr(dashboard, "VOCAB_PATH", vocab_path)
        monkeypatch.setattr(dashboard, "CLIPPINGS_PATH", clippings_path)
        monkeypatch.setattr(dashboard, "THUMBNAILS_CACHE", os.path.join(tmpdir, "thumbnails"))
        monkeypatch.setattr(dashboard, "WEB", web_dir)

        # 1. cc.db with:
        # - Local downloaded item (p_isArchived = 0)
        # - Amazon Cloud archived item (p_isArchived = 1)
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
        cur.execute("CREATE TABLE Series (d_seriesId TEXT, d_itemCdeKey TEXT, d_itemPosition REAL, d_itemPositionLabel TEXT, d_itemType TEXT)")
        cur.execute("""
        INSERT INTO Entries VALUES (
            'uuid-local', 'Entry:Item', '/mnt/us/documents/Local.azw3',
            1600000000, 1599000000, '2020-01-01', 0, 0, 1024000, 1000000, 1,
            'w1', 'guid-local', 'application/x-mobipocket-ebook',
            'Local Book', 'Author Local', '[{"name":{"display":"Author Local"}}]',
            'B00LOCAL', 'EBOK', 'Pub1', 'en', 100.0, 2, 0
        )""")
        cur.execute("""
        INSERT INTO Entries VALUES (
            'uuid-cloud', 'Entry:Item', NULL,
            1600005000, 1599005000, '2020-01-01', 0, 0, NULL, NULL, 0,
            'w2', 'guid-cloud', 'application/x-mobipocket-ebook',
            'Cloud Book', 'Author Cloud', '[{"name":{"display":"Author Cloud"}}]',
            'B00CLOUD', 'EBOK', 'Pub2', 'en', NULL, 0, 1
        )""")
        con.commit()
        con.close()

        # 2. vocab.db with an entry for a synthetic book not in cc.db
        v_con = sqlite3.connect(vocab_path)
        v_cur = v_con.cursor()
        v_cur.execute("CREATE TABLE WORDS (id TEXT, word_key TEXT, word TEXT, stem TEXT, category INTEGER, timestamp INTEGER, profileid TEXT)")
        v_cur.execute("CREATE TABLE LOOKUPS (id TEXT, word_key TEXT, book_key TEXT, dict_key TEXT, pos TEXT, usage TEXT, timestamp INTEGER)")
        v_cur.execute("CREATE TABLE BOOK_INFO (id TEXT, asin TEXT, guid TEXT, lang TEXT, title TEXT, authors TEXT)")
        v_cur.execute("CREATE TABLE DICTS (id TEXT, asin TEXT, langin TEXT, langout TEXT)")
        v_cur.execute("INSERT INTO WORDS VALUES ('en:test', 'en:test', 'test', 'test', 0, 1600000000000, 'default')")
        v_cur.execute("INSERT INTO BOOK_INFO VALUES ('B00SYNTH', 'B00SYNTH', 'guid-synth', 'en', 'Synthetic Vocab Book', 'Synthetic Author')")
        v_cur.execute("INSERT INTO LOOKUPS VALUES ('l1', 'en:test', 'B00SYNTH', 'd1', '100', 'Usage sentence.', 1600000000000)")
        v_con.commit()
        v_con.close()

        dashboard.build()

        with open(os.path.join(web_dir, "library.json"), "r", encoding="utf-8") as f:
            d = json.load(f)

        assert d["totals"]["books"] == 3
        assert d["totals"]["on_device_books"] == 2
        assert d["totals"]["archived_books"] == 1

        books_by_title = {b["title"]: b for b in d["books"]}

        local_book = books_by_title["Local Book"]
        assert local_book["on_device"] is True
        assert local_book["isArchived"] == 0

        cloud_book = books_by_title["Cloud Book"]
        assert cloud_book["on_device"] is True
        assert cloud_book["isArchived"] == 1

        synth_book = books_by_title["Synthetic Vocab Book"]
        assert synth_book["on_device"] is False
        assert synth_book["isArchived"] is None


def test_dashboard_build_abandoned_status_for_deleted_reading_books(monkeypatch):
    """Test that books in reading state become abandoned when deleted from device."""
    with tempfile.TemporaryDirectory() as tmpdir:
        repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        rd_dir = os.path.join(repo_root, "reader-dashboard")
        if rd_dir not in sys.path:
            sys.path.insert(0, rd_dir)
        import dashboard

        web_dir = os.path.join(tmpdir, "web")
        db_path = os.path.join(tmpdir, "cc.db")
        clippings_path = os.path.join(tmpdir, "My Clippings.txt")
        vocab_path = os.path.join(tmpdir, "vocab.db")
        fmcache_path = os.path.join(tmpdir, "fmcache.db")

        monkeypatch.setattr(dashboard, "CACHE", tmpdir)
        monkeypatch.setattr(dashboard, "DB_PATH", db_path)
        monkeypatch.setattr(dashboard, "FMCACHE_PATH", fmcache_path)
        monkeypatch.setattr(dashboard, "VOCAB_PATH", vocab_path)
        monkeypatch.setattr(dashboard, "CLIPPINGS_PATH", clippings_path)
        monkeypatch.setattr(dashboard, "THUMBNAILS_CACHE", os.path.join(tmpdir, "thumbnails"))
        monkeypatch.setattr(dashboard, "WEB", web_dir)

        # 1. Initial build: Book 1 is read (100%), Book 2 is reading (50%)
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
        cur.execute("CREATE TABLE Series (d_seriesId TEXT, d_itemCdeKey TEXT, d_itemPosition REAL, d_itemPositionLabel TEXT, d_itemType TEXT)")
        cur.execute("""
        INSERT INTO Entries VALUES (
            'uuid-1', 'Entry:Item', '/mnt/us/documents/Finished.azw3',
            1600000000, 1599000000, '2020-01-01', 0, 0, 1024000, 1000000, 1,
            'w1', 'guid-1', 'application/x-mobipocket-ebook',
            'Finished Book', 'Author 1', '[{"name":{"display":"Author 1"}}]',
            'B00FIN', 'EBOK', 'Pub1', 'en', 100.0, 2, 0
        )""")
        cur.execute("""
        INSERT INTO Entries VALUES (
            'uuid-2', 'Entry:Item', '/mnt/us/documents/Unfinished.azw3',
            1600005000, 1599005000, '2020-01-01', 0, 0, 1024000, 1000000, 1,
            'w2', 'guid-2', 'application/x-mobipocket-ebook',
            'Unfinished Book', 'Author 2', '[{"name":{"display":"Author 2"}}]',
            'B00UNFIN', 'EBOK', 'Pub2', 'en', 50.0, 1, 0
        )""")
        con.commit()
        con.close()

        dashboard.build()

        # 2. Both books are deleted from cc.db (no longer on device)
        con = sqlite3.connect(db_path)
        cur = con.cursor()
        cur.execute("DELETE FROM Entries")
        con.commit()
        con.close()

        dashboard.build()

        with open(os.path.join(web_dir, "library.json"), "r", encoding="utf-8") as f:
            d = json.load(f)

        books_by_title = {b["title"]: b for b in d["books"]}
        assert books_by_title["Finished Book"]["read_status"] == "read"
        assert books_by_title["Finished Book"]["on_device"] is False

        assert books_by_title["Unfinished Book"]["read_status"] == "abandoned"
        assert books_by_title["Unfinished Book"]["on_device"] is False


def test_dashboard_on_device_clippings_and_vocab_retention_when_pruned(monkeypatch):
    """Test that on-device books retain clippings and vocabulary from archive.json when My Clippings.txt is pruned."""
    with tempfile.TemporaryDirectory() as tmpdir:
        repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        rd_dir = os.path.join(repo_root, "reader-dashboard")
        if rd_dir not in sys.path:
            sys.path.insert(0, rd_dir)
        import dashboard

        web_dir = os.path.join(tmpdir, "web")
        db_path = os.path.join(tmpdir, "cc.db")
        clippings_path = os.path.join(tmpdir, "My Clippings.txt")
        vocab_path = os.path.join(tmpdir, "vocab.db")
        fmcache_path = os.path.join(tmpdir, "fmcache.db")

        monkeypatch.setattr(dashboard, "CACHE", tmpdir)
        monkeypatch.setattr(dashboard, "DB_PATH", db_path)
        monkeypatch.setattr(dashboard, "FMCACHE_PATH", fmcache_path)
        monkeypatch.setattr(dashboard, "VOCAB_PATH", vocab_path)
        monkeypatch.setattr(dashboard, "CLIPPINGS_PATH", clippings_path)
        monkeypatch.setattr(dashboard, "THUMBNAILS_CACHE", os.path.join(tmpdir, "thumbnails"))
        monkeypatch.setattr(dashboard, "WEB", web_dir)

        # 1. Active on-device book in cc.db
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
        cur.execute("CREATE TABLE Series (d_seriesId TEXT, d_itemCdeKey TEXT, d_itemPosition REAL, d_itemPositionLabel TEXT, d_itemType TEXT)")
        cur.execute("""
        INSERT INTO Entries VALUES (
            'uuid-active', 'Entry:Item', '/mnt/us/documents/Active.azw3',
            1600000000, 1599000000, '2020-01-01', 0, 0, 1024000, 1000000, 1,
            'w1', 'guid-active', 'application/x-mobipocket-ebook',
            'Active Book', 'Author Active', '[{"name":{"display":"Author Active"}}]',
            'B00ACTIVE', 'EBOK', 'Pub1', 'en', 60.0, 1, 0
        )""")
        con.commit()
        con.close()

        # 2. Add initial clippings
        with open(clippings_path, "w", encoding="utf-8") as f:
            f.write(
                "Active Book (Author Active)\n- Your Highlight on page 10 | location 100 | Added on Friday, May 15, 2020\n\nImportant highlight\n==========\n"
            )

        # 3. Add initial vocabulary
        v_con = sqlite3.connect(vocab_path)
        v_cur = v_con.cursor()
        v_cur.execute("CREATE TABLE WORDS (id TEXT, word_key TEXT, word TEXT, stem TEXT, category INTEGER, timestamp INTEGER, profileid TEXT)")
        v_cur.execute("CREATE TABLE LOOKUPS (id TEXT, word_key TEXT, book_key TEXT, dict_key TEXT, pos TEXT, usage TEXT, timestamp INTEGER)")
        v_cur.execute("CREATE TABLE BOOK_INFO (id TEXT, asin TEXT, guid TEXT, lang TEXT, title TEXT, authors TEXT)")
        v_cur.execute("CREATE TABLE DICTS (id TEXT, asin TEXT, langin TEXT, langout TEXT)")
        v_cur.execute("INSERT INTO WORDS VALUES ('en:test', 'en:test', 'test', 'test', 0, 1600000000000, 'default')")
        v_cur.execute("INSERT INTO BOOK_INFO VALUES ('B00ACTIVE', 'B00ACTIVE', 'guid-active', 'en', 'Active Book', 'Author Active')")
        v_cur.execute("INSERT INTO LOOKUPS VALUES ('l1', 'en:test', 'B00ACTIVE', 'd1', '100', 'Usage sentence.', 1600000000000)")
        v_con.commit()
        v_con.close()

        # First build
        dashboard.build()

        with open(os.path.join(web_dir, "library.json"), "r", encoding="utf-8") as f:
            d1 = json.load(f)
        b1 = d1["books"][0]
        assert b1["on_device"] is True
        assert len(b1["clippings"]) == 1
        assert b1["clippings"][0]["text"] == "Important highlight"
        assert len(b1["vocabulary"]) == 1

        # 4. Prune clippings and vocab, but leave book in cc.db (on_device = True)
        with open(clippings_path, "w", encoding="utf-8") as f:
            f.write("")

        v_con = sqlite3.connect(vocab_path)
        v_cur = v_con.cursor()
        v_cur.execute("DELETE FROM LOOKUPS")
        v_con.commit()
        v_con.close()

        # Second build (pruned clippings & vocab)
        dashboard.build()

        with open(os.path.join(web_dir, "library.json"), "r", encoding="utf-8") as f:
            d2 = json.load(f)
        b2 = d2["books"][0]
        assert b2["on_device"] is True
        assert len(b2["clippings"]) == 1, "Clippings should be preserved from archive.json when My Clippings.txt is pruned"
        assert b2["clippings"][0]["text"] == "Important highlight"
        assert len(b2["vocabulary"]) == 1, "Vocabulary should be preserved from archive.json when vocab.db is cleared"


def test_dashboard_cde_collision_isolation(monkeypatch):
    """Test that colliding cdeKeys across multiple books do not cross-contaminate stats or drop archived books."""
    with tempfile.TemporaryDirectory() as tmpdir:
        repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        rd_dir = os.path.join(repo_root, "reader-dashboard")
        if rd_dir not in sys.path:
            sys.path.insert(0, rd_dir)
        import dashboard

        web_dir = os.path.join(tmpdir, "web")
        db_path = os.path.join(tmpdir, "cc.db")
        clippings_path = os.path.join(tmpdir, "My Clippings.txt")
        vocab_path = os.path.join(tmpdir, "vocab.db")
        fmcache_path = os.path.join(tmpdir, "fmcache.db")

        monkeypatch.setattr(dashboard, "CACHE", tmpdir)
        monkeypatch.setattr(dashboard, "DB_PATH", db_path)
        monkeypatch.setattr(dashboard, "FMCACHE_PATH", fmcache_path)
        monkeypatch.setattr(dashboard, "VOCAB_PATH", vocab_path)
        monkeypatch.setattr(dashboard, "CLIPPINGS_PATH", clippings_path)
        monkeypatch.setattr(dashboard, "THUMBNAILS_CACHE", os.path.join(tmpdir, "thumbnails"))
        monkeypatch.setattr(dashboard, "WEB", web_dir)

        # 1. Initial state: 2 distinct books sharing the same cdeKey ('B004N622EY')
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
        cur.execute("CREATE TABLE Series (d_seriesId TEXT, d_itemCdeKey TEXT, d_itemPosition REAL, d_itemPositionLabel TEXT, d_itemType TEXT)")
        cur.execute("""
        INSERT INTO Entries VALUES (
            'uuid-mistborn-1', 'Entry:Item', '/mnt/us/documents/Mistborn 1.azw3',
            1600000000, 1599000000, '2020-01-01', 0, 0, 1024000, 1000000, 1,
            'w1', 'guid-mistborn-1', 'application/x-mobipocket-ebook',
            'Mistborn: 1', 'Sanderson, Brandon', '[{"name":{"display":"Brandon Sanderson"}}]',
            'B004N622EY', 'EBOK', 'Tor', 'en', 100.0, 2, 0
        )""")
        cur.execute("""
        INSERT INTO Entries VALUES (
            'uuid-final-empire', 'Entry:Item', '/mnt/us/documents/The Final Empire.azw3',
            1600005000, 1599005000, '2020-01-01', 0, 0, 1024000, 1000000, 1,
            'w2', 'guid-final-empire', 'application/x-mobipocket-ebook',
            'The Final Empire', 'Sanderson, Brandon', '[{"name":{"display":"Brandon Sanderson"}}]',
            'B004N622EY', 'EBOK', 'Tor', 'en', 25.0, 1, 0
        )""")
        con.commit()
        con.close()

        # Build 1
        dashboard.build()

        with open(os.path.join(web_dir, "library.json"), "r", encoding="utf-8") as f:
            d1 = json.load(f)
        assert d1["totals"]["books"] == 2
        books_by_uuid = {b["uuid"]: b for b in d1["books"]}
        assert books_by_uuid["uuid-mistborn-1"]["read_status"] == "read"
        assert books_by_uuid["uuid-final-empire"]["read_status"] == "reading"

        # 2. Delete 'The Final Empire' from cc.db (only 'Mistborn: 1' remains on device)
        con = sqlite3.connect(db_path)
        cur = con.cursor()
        cur.execute("DELETE FROM Entries WHERE p_uuid='uuid-final-empire'")
        con.commit()
        con.close()

        # Build 2
        dashboard.build()

        with open(os.path.join(web_dir, "library.json"), "r", encoding="utf-8") as f:
            d2 = json.load(f)

        assert d2["totals"]["books"] == 2, "Both books should still be present (1 active, 1 archived)"
        assert d2["totals"]["on_device_books"] == 1
        assert d2["totals"]["archived_books"] == 1

        b_map = {b["uuid"]: b for b in d2["books"]}
        assert "uuid-mistborn-1" in b_map
        assert "uuid-final-empire" in b_map

        b_active = b_map["uuid-mistborn-1"]
        b_archived = b_map["uuid-final-empire"]

        assert b_active["on_device"] is True
        assert b_active["read_status"] == "read"
        assert b_active["title"] == "Mistborn: 1"

        assert b_archived["on_device"] is False
        assert b_archived["read_status"] == "abandoned"  # Was reading -> abandoned
        assert b_archived["title"] == "The Final Empire"


def test_dashboard_load_existing_archive_warnings(capsys):
    """Test that corrupt archive files produce explicit warnings instead of being silently swallowed."""
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    rd_dir = os.path.join(repo_root, "reader-dashboard")
    if rd_dir not in sys.path:
        sys.path.insert(0, rd_dir)
    import dashboard

    with tempfile.TemporaryDirectory() as tmpdir:
        archive_path = os.path.join(tmpdir, "archive.json")
        web_dir = os.path.join(tmpdir, "web")
        os.makedirs(web_dir, exist_ok=True)

        # 1. Corrupt JSON syntax
        with open(archive_path, "w", encoding="utf-8") as f:
            f.write("{ invalid json syntax ...")

        res = dashboard._load_existing_archive(tmpdir, web_dir)
        assert res == []
        captured = capsys.readouterr()
        assert "warning: failed to read" in captured.out
        assert archive_path in captured.out

        # 2. Invalid archive schema (not dict with "books" list)
        with open(archive_path, "w", encoding="utf-8") as f:
            json.dump({"unexpected": "schema"}, f)

        res = dashboard._load_existing_archive(tmpdir, web_dir)
        assert res == []
        captured = capsys.readouterr()
        assert "warning: invalid archive format in" in captured.out


def test_dashboard_clippings_archived_title_match_and_unmatched_reporting(monkeypatch, capsys):
    """Test matching clippings against archived titles when active title differs, and reporting unmatched clipping count."""
    with tempfile.TemporaryDirectory() as tmpdir:
        repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        rd_dir = os.path.join(repo_root, "reader-dashboard")
        if rd_dir not in sys.path:
            sys.path.insert(0, rd_dir)
        import dashboard

        web_dir = os.path.join(tmpdir, "web")
        db_path = os.path.join(tmpdir, "cc.db")
        clippings_path = os.path.join(tmpdir, "My Clippings.txt")
        vocab_path = os.path.join(tmpdir, "vocab.db")
        fmcache_path = os.path.join(tmpdir, "fmcache.db")

        monkeypatch.setattr(dashboard, "CACHE", tmpdir)
        monkeypatch.setattr(dashboard, "DB_PATH", db_path)
        monkeypatch.setattr(dashboard, "FMCACHE_PATH", fmcache_path)
        monkeypatch.setattr(dashboard, "VOCAB_PATH", vocab_path)
        monkeypatch.setattr(dashboard, "CLIPPINGS_PATH", clippings_path)
        monkeypatch.setattr(dashboard, "THUMBNAILS_CACHE", os.path.join(tmpdir, "thumbnails"))
        monkeypatch.setattr(dashboard, "WEB", web_dir)

        # Pre-populate archive.json where title is "The Way of Kings"
        archive_file = os.path.join(tmpdir, "archive.json")
        with open(archive_file, "w", encoding="utf-8") as f:
            json.dump({
                "books": [{
                    "uuid": "uuid-wok",
                    "title": "The Way of Kings",
                    "author": "Brandon Sanderson",
                    "cdeKey": "B00KINGS",
                    "guid": "guid-wok",
                    "on_device": True,
                    "stats": {"minutes": 100},
                    "read_status": "reading"
                }]
            }, f)

        # cc.db has entry with slightly different title: "The Way of Kings: Special Edition"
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
        cur.execute("CREATE TABLE Series (d_seriesId TEXT, d_itemCdeKey TEXT, d_itemPosition REAL, d_itemPositionLabel TEXT, d_itemType TEXT)")
        cur.execute("""
        INSERT INTO Entries VALUES (
            'uuid-wok', 'Entry:Item', '/mnt/us/documents/The Way of Kings.azw3',
            1600000000, 1599000000, '2020-01-01', 0, 0, 1024000, 1000000, 1,
            'w1', 'guid-wok', 'application/x-mobipocket-ebook',
            'The Way of Kings: Special Edition', 'Sanderson, Brandon', '[{"name":{"display":"Brandon Sanderson"}}]',
            'B00KINGS', 'EBOK', 'Tor', 'en', 50.0, 1, 0
        )""")
        con.commit()
        con.close()

        # My Clippings.txt has highlights for "The Way of Kings" (matches archive title)
        # AND highlights for an unmatched book "Unmatched Random Title"
        with open(clippings_path, "w", encoding="utf-8") as f:
            f.write(
                "The Way of Kings (Brandon Sanderson)\n- Your Highlight on page 10 | location 100 | Added on Friday, May 15, 2020\n\nLife before death.\n==========\n"
                "Unmatched Random Title (Unknown Author)\n- Your Highlight on page 5 | location 50 | Added on Friday, May 15, 2020\n\nSome orphan quote.\n==========\n"
            )

        dashboard.build()

        with open(os.path.join(web_dir, "library.json"), "r", encoding="utf-8") as f:
            d = json.load(f)

        assert d["totals"]["clippings_count"] == 2
        assert d["totals"]["unmatched_clippings_count"] == 1
        assert d["clippings"]["stats"]["unmatched_clippings"] == 1

        books = {b["uuid"]: b for b in d["books"]}
        wok = books["uuid-wok"]
        assert len(wok["clippings"]) == 1
        assert wok["clippings"][0]["text"] == "Life before death."

        captured = capsys.readouterr()
        assert "2 clippings (1 unmatched)" in captured.out


def test_dashboard_sync_local_clippings_merge(monkeypatch):
    """Test that sync_local merges incoming clippings with cached clippings instead of overwriting."""
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    rd_dir = os.path.join(repo_root, "reader-dashboard")
    if rd_dir not in sys.path:
        sys.path.insert(0, rd_dir)
    import dashboard
    from kindle_reading_dashboard.clippings import parse_clippings

    with tempfile.TemporaryDirectory() as tmpdir:
        docs_cache = os.path.join(tmpdir, "cache", "documents")
        os.makedirs(docs_cache, exist_ok=True)
        cached_clippings = os.path.join(docs_cache, "My Clippings.txt")

        # Cache already has 2 clippings
        with open(cached_clippings, "w", encoding="utf-8") as f:
            f.write(
                "Book A (Author A)\n- Your Highlight on page 1 | location 10 | Added on Monday\n\nQuote A\n==========\n"
                "Book B (Author B)\n- Your Highlight on page 2 | location 20 | Added on Tuesday\n\nQuote B\n==========\n"
            )

        # Mounted USB Kindle docs has Book B + newly added Book C (Book A was pruned on device)
        mounted_docs = os.path.join(tmpdir, "mounted", "documents")
        os.makedirs(mounted_docs, exist_ok=True)
        mounted_clippings = os.path.join(mounted_docs, "My Clippings.txt")
        with open(mounted_clippings, "w", encoding="utf-8") as f:
            f.write(
                "Book B (Author B)\n- Your Highlight on page 2 | location 20 | Added on Tuesday\n\nQuote B\n==========\n"
                "Book C (Author C)\n- Your Highlight on page 3 | location 30 | Added on Wednesday\n\nQuote C\n==========\n"
            )

        monkeypatch.setattr(dashboard, "CACHE", os.path.join(tmpdir, "cache"))
        monkeypatch.setattr(dashboard, "DOCS_CACHE", docs_cache)
        monkeypatch.setattr(dashboard, "CLIPPINGS_PATH", cached_clippings)
        monkeypatch.setattr(dashboard, "VOCAB_PATH", os.path.join(tmpdir, "cache", "vocab.db"))
        monkeypatch.setattr(dashboard, "THUMBNAILS_CACHE", os.path.join(tmpdir, "cache", "thumbnails"))
        monkeypatch.setattr(dashboard, "DB_PATH", os.path.join(tmpdir, "cache", "cc.db"))
        monkeypatch.setattr(dashboard, "FMCACHE_PATH", os.path.join(tmpdir, "cache", "fmcache.db"))

        dashboard.sync_local(mounted_docs)

        # Verify cached My Clippings.txt now has all 3 books (Book A retained, Book B deduplicated, Book C added)
        parsed = parse_clippings(cached_clippings)
        assert parsed["stats"]["total_clippings"] == 3
        titles = {c["title"] for c in parsed["clippings"]}
        assert titles == {"Book A", "Book B", "Book C"}





