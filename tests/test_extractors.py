import os
import sqlite3
import tempfile
import pytest
from kindle_reading_dashboard.vocab import load_vocabulary
from kindle_reading_dashboard.clippings import parse_clippings
from kindle_reading_dashboard.xray import parse_xray, parse_phl, parse_end_actions
from kindle_reading_dashboard.timer_stats import compute_timer_stats
from kindle_reading_dashboard.telemetry import parse_fmcache_telemetry


def create_mock_vocab_db(path):
    con = sqlite3.connect(path)
    cur = con.cursor()
    cur.execute("""
    CREATE TABLE WORDS (
        id TEXT PRIMARY KEY,
        word_key TEXT,
        word TEXT,
        stem TEXT,
        category INTEGER,
        timestamp INTEGER,
        profileid TEXT
    )""")
    cur.execute("""
    CREATE TABLE LOOKUPS (
        id TEXT PRIMARY KEY,
        word_key TEXT,
        book_key TEXT,
        dict_key TEXT,
        pos TEXT,
        usage TEXT,
        timestamp INTEGER
    )""")
    cur.execute("""
    CREATE TABLE BOOK_INFO (
        id TEXT PRIMARY KEY,
        asin TEXT,
        guid TEXT,
        lang TEXT,
        title TEXT,
        authors TEXT
    )""")
    cur.execute("""
    CREATE TABLE DICTS (
        id TEXT PRIMARY KEY,
        asin TEXT,
        langin TEXT,
        langout TEXT
    )""")

    # Insert mock data
    cur.execute("INSERT INTO WORDS VALUES ('en:ephemeral', 'en:ephemeral', 'ephemeral', 'ephemeral', 0, 1600000000000, 'default')")
    cur.execute("INSERT INTO WORDS VALUES ('en:serendipity', 'en:serendipity', 'serendipity', 'serendipity', 100, 1600005000000, 'default')")

    cur.execute("INSERT INTO BOOK_INFO VALUES ('B00TEST1', 'B00TEST1', 'guid-123', 'en', 'Test Book Title', 'Test Author')")
    cur.execute("INSERT INTO DICTS VALUES ('d1', 'B00DICT1', 'en', 'en')")

    cur.execute("INSERT INTO LOOKUPS VALUES ('l1', 'en:ephemeral', 'B00TEST1', 'd1', '1234', 'It was an ephemeral moment.', 1600000000000)")
    cur.execute("INSERT INTO LOOKUPS VALUES ('l2', 'en:serendipity', 'B00TEST1', 'd1', '5678', 'A pure stroke of serendipity occurred.', 1600005000000)")
    con.commit()
    con.close()


def test_vocab_extraction():
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as tf:
        db_path = tf.name
    try:
        create_mock_vocab_db(db_path)
        data = load_vocabulary(db_path)
        assert data["stats"]["total_words"] == 2
        assert data["stats"]["total_lookups"] == 2
        assert data["stats"]["mastered_words"] == 1
        assert data["stats"]["learning_words"] == 1
        assert len(data["words"]) == 2
        word_map = {w["word"]: w for w in data["words"]}
        assert "ephemeral" in word_map
        assert word_map["ephemeral"]["lookups"][0]["usage"] == "It was an ephemeral moment."
        assert "B00TEST1" in data["by_book"]
        assert len(data["by_book"]["B00TEST1"]) == 2
        assert "books" in data
        assert "B00TEST1" in data["books"]
        assert data["books"]["B00TEST1"]["title"] == "Test Book Title"
    finally:
        if os.path.exists(db_path):
            os.remove(db_path)


def test_vocab_extraction_legacy_schema():
    # Test older firmware schema (e.g. FW 5.11.2) where WORDS has no profileid column
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as tf:
        db_path = tf.name
    try:
        con = sqlite3.connect(db_path)
        cur = con.cursor()
        cur.execute("CREATE TABLE WORDS (id TEXT, word_key TEXT, word TEXT, stem TEXT, category INTEGER, timestamp INTEGER)")
        cur.execute("CREATE TABLE LOOKUPS (id TEXT, word_key TEXT, book_key TEXT, dict_key TEXT, pos TEXT, usage TEXT, timestamp INTEGER)")
        cur.execute("INSERT INTO WORDS VALUES ('en:ubiquitous', 'en:ubiquitous', 'ubiquitous', 'ubiquitous', 0, 1500000000000)")
        cur.execute("INSERT INTO LOOKUPS VALUES ('l1', 'en:ubiquitous', 'B00TEST1', 'd1', '100', 'Smartphones are ubiquitous.', 1500000000000)")
        con.commit()
        con.close()

        data = load_vocabulary(db_path)
        assert data["stats"]["total_words"] == 1
        assert data["stats"]["total_lookups"] == 1
        assert data["words"][0]["word"] == "ubiquitous"
        assert data["words"][0]["lookups"][0]["usage"] == "Smartphones are ubiquitous."
    finally:
        if os.path.exists(db_path):
            os.remove(db_path)


def test_clippings_extraction():
    sample_clippings = """1984 (George Orwell)
- Your Highlight on page 42 | location 530-532 | Added on Thursday, May 14, 2020 6:22:15 PM

War is peace. Freedom is slavery. Ignorance is strength.
==========
1984 (George Orwell)
- Your Note on page 42 | location 532 | Added on Thursday, May 14, 2020 6:23:01 PM

The party slogan.
==========
Der Steppenwolf (Hermann Hesse)
- Ihre Markierung auf Seite 15 | Position 210-212 | Hinzugefügt am Sonntag, 10. Mai 2020 15:30:00

Die meisten Menschen wollen nicht schwimmen, bevor sie es können.
==========
"""
    data = parse_clippings(sample_clippings)
    assert data["stats"]["total_clippings"] == 3
    assert data["stats"]["highlights"] == 2
    assert data["stats"]["notes"] == 1
    assert len(data["clippings"]) == 3

    c0 = data["clippings"][0]
    assert c0["title"] == "1984"
    assert c0["author"] == "George Orwell"
    assert c0["type"] == "highlight"
    assert c0["page"] == 42
    assert c0["location"] == "530-532"
    assert c0["text"] == "War is peace. Freedom is slavery. Ignorance is strength."

    c2 = data["clippings"][2]
    assert c2["title"] == "Der Steppenwolf"
    assert c2["author"] == "Hermann Hesse"
    assert c2["type"] == "highlight"
    assert c2["page"] == 15
    assert c2["location"] == "210-212"


def test_merge_clippings_text():
    from kindle_reading_dashboard.clippings import merge_clippings_text, merge_clippings_bytes

    existing = """1984 (George Orwell)
- Your Highlight on page 42 | location 530-532 | Added on Thursday, May 14, 2020 6:22:15 PM

War is peace.
==========
Der Steppenwolf (Hermann Hesse)
- Ihre Markierung auf Seite 15 | Position 210-212 | Hinzugefügt am Sonntag, 10. Mai 2020 15:30:00

Quote 1.
==========
"""

    incoming_pruned_and_new = """Der Steppenwolf (Hermann Hesse)
- Ihre Markierung auf Seite 15 | Position 210-212 | Hinzugefügt am Sonntag, 10. Mai 2020 15:30:00

Quote 1.
==========
Brave New World (Aldous Huxley)
- Your Highlight on page 10 | location 100 | Added on Friday, May 15, 2020 1:00:00 PM

Community, Identity, Stability.
==========
"""

    merged = merge_clippings_text(existing, incoming_pruned_and_new)
    data = parse_clippings(merged)
    assert data["stats"]["total_clippings"] == 3
    titles = [c["title"] for c in data["clippings"]]
    assert titles == ["1984", "Der Steppenwolf", "Brave New World"]

    # Test merge with empty existing
    merged_empty_existing = merge_clippings_text("", incoming_pruned_and_new)
    assert parse_clippings(merged_empty_existing)["stats"]["total_clippings"] == 2

    # Test merge with empty incoming
    merged_empty_incoming = merge_clippings_text(existing, "")
    assert parse_clippings(merged_empty_incoming)["stats"]["total_clippings"] == 2

    # Test merge_clippings_bytes
    existing_bytes = ("\ufeff" + existing).encode("utf-8")
    incoming_bytes = incoming_pruned_and_new.encode("utf-8")
    merged_b = merge_clippings_bytes(existing_bytes, incoming_bytes)
    assert isinstance(merged_b, bytes)
    assert parse_clippings(merged_b.decode("utf-8-sig"))["stats"]["total_clippings"] == 3


def test_timer_stats():
    tm = {
        "version": 1,
        "totalTime": 3600000,
        "totalWords": 15000,
        "totalPercent": 0.5,
        "averageCalculator": {
            "normalDistributions": [
                {"count": 10, "sum": 2500.0, "sumOfSquares": 650000.0},
                {"count": 10, "sum": 2700.0, "sumOfSquares": 750000.0}
            ],
            "outliers": [[50.0, 950.0]],
            "samples1": [250.0],
            "samples2": [270.0],
        }
    }
    bi = {"numberOfWords": 30000}
    stats = compute_timer_stats(tm, bi)
    assert stats["minutes"] == 60.0
    assert stats["hours"] == 1.0
    assert stats["words_read"] == 15000
    assert stats["wpm_reading"] == 250
    assert stats["wpm_variance"] == 2500.0
    assert stats["wpm_std_dev"] == 50.0
    assert len(stats["clusters"]) == 2
    assert stats["clusters"][0]["label"] == "Reading"
    assert stats["clusters"][0]["wpm"] == 250
    assert stats["outliers_count"] == 2
    assert stats["outliers"] == [50.0, 950.0]
    assert stats["samples_recorded"] == 2
    assert stats["book_words"] == 30000


def test_telemetry_extraction():
    records = [
        ("ereader_open_book", '{"asin":"B00TEST1","reading_position":100,"timestamp":1600000000000}', 1600000000000),
        ("ereader_close_book", '{"asin":"B00TEST1","reading_position":200,"session_duration":60000,"timestamp":1600000060000}', 1600000060000),
        ("eink_end_actions_class_instance", '{"asin":"B00TEST1","timestamp":1600000100000}', 1600000100000),
        ("mar_content_readstate_update_success", '{"updated_asin":"B00TEST1","read_state":"READ"}', 1600000100000),
    ]
    sessions = [
        ('{"payload":{"asin":"B00TEST1","start_timestamp":1600000000000,"end_timestamp":1600000060000,"start_reading_location":100,"end_reading_location":200,"is_complete":true}}',)
    ]
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as tf:
        fm_path = tf.name
    try:
        con = sqlite3.connect(fm_path)
        cur = con.cursor()
        cur.execute("CREATE TABLE records (schema_name TEXT, record TEXT, created_timestamp INTEGER)")
        cur.execute("CREATE TABLE reading_sessions (session TEXT)")
        cur.executemany("INSERT INTO records VALUES (?, ?, ?)", records)
        cur.executemany("INSERT INTO reading_sessions VALUES (?)", sessions)
        con.commit()
        con.close()

        tel = parse_fmcache_telemetry(fm_path)
        assert "B00TEST1" in tel["books"]
        b_tel = tel["books"]["B00TEST1"]
        assert len(b_tel["open_events"]) == 1
        assert len(b_tel["close_events"]) == 1
        assert len(b_tel["completion_events"]) == 1
        assert b_tel["read_state"] == "READ"
        assert len(b_tel["sessions"]) == 1
    finally:
        if os.path.exists(fm_path):
            os.remove(fm_path)


def test_xray_sqlite_and_json():
    # 1. Test JSON format X-Ray
    xray_json = {
        "ASIN": "B00TEST1",
        "characters": [{"name": "Winston Smith", "description": "Protagonist", "count": 45}],
        "topics": [{"name": "Ingsoc", "description": "English Socialism", "count": 12}]
    }
    with tempfile.NamedTemporaryFile(suffix=".xray", mode="w", delete=False) as tf:
        import json
        json.dump(xray_json, tf)
        xray_path = tf.name
    try:
        data = parse_xray(xray_path)
        assert len(data["characters"]) == 1
        assert data["characters"][0]["name"] == "Winston Smith"
        assert len(data["topics"]) == 1
    finally:
        if os.path.exists(xray_path):
            os.remove(xray_path)

    # 2. Test SQLite format X-Ray
    with tempfile.NamedTemporaryFile(suffix=".xray", delete=False) as tf:
        xray_sqlite_path = tf.name
    try:
        con = sqlite3.connect(xray_sqlite_path)
        cur = con.cursor()
        cur.execute("CREATE TABLE entity (id INTEGER PRIMARY KEY, label TEXT, type INTEGER, count INTEGER, has_info_card INTEGER)")
        cur.execute("CREATE TABLE topic (entity_id INTEGER, description TEXT)")
        cur.execute("CREATE TABLE occurrence (entity_id INTEGER, start INTEGER, length INTEGER)")
        cur.execute("CREATE TABLE chapter (id INTEGER PRIMARY KEY, start INTEGER, end INTEGER, name TEXT)")

        cur.execute("INSERT INTO entity VALUES (1, 'Harry Potter', 1, 150, 1)")
        cur.execute("INSERT INTO topic VALUES (1, 'The boy who lived')")
        cur.execute("INSERT INTO occurrence VALUES (1, 100, 12)")
        cur.execute("INSERT INTO occurrence VALUES (1, 500, 12)")

        cur.execute("INSERT INTO entity VALUES (2, 'Hogwarts', 2, 80, 1)")
        cur.execute("INSERT INTO topic VALUES (2, 'School of Witchcraft and Wizardry')")

        cur.execute("INSERT INTO chapter VALUES (1, 0, 5000, 'Chapter 1: The Boy Who Lived')")
        con.commit()
        con.close()

        data_sql = parse_xray(xray_sqlite_path)
        assert len(data_sql["characters"]) == 1
        assert data_sql["characters"][0]["name"] == "Harry Potter"
        assert data_sql["characters"][0]["description"] == "The boy who lived"
        assert len(data_sql["characters"][0]["occurrences"]) == 2
        assert len(data_sql["topics"]) == 1
        assert data_sql["topics"][0]["name"] == "Hogwarts"
        assert len(data_sql["chapters"]) == 1
        assert data_sql["stats"]["total_occurrences"] == 2
    finally:
        if os.path.exists(xray_sqlite_path):
            os.remove(xray_sqlite_path)


def test_phl_and_end_actions():
    # Popular Highlights
    phl_json = [{"start": 1000, "end": 1080, "highlight_count": 523}]
    with tempfile.NamedTemporaryFile(suffix=".phl", mode="w", delete=False) as tf:
        import json
        json.dump(phl_json, tf)
        phl_path = tf.name
    try:
        phl_data = parse_phl(phl_path)
        assert len(phl_data) == 1
        assert phl_data[0]["highlight_count"] == 523
    finally:
        if os.path.exists(phl_path):
            os.remove(phl_path)

    # End Actions
    ea_json = {"asin": "B00TEST1", "goodreads": {"rating": 4.6, "ratings_count": 9820}}
    with tempfile.NamedTemporaryFile(suffix=".ea", mode="w", delete=False) as tf:
        import json
        json.dump(ea_json, tf)
        ea_path = tf.name
    try:
        ea_data = parse_end_actions(ea_path)
        assert ea_data["asin"] == "B00TEST1"
        assert ea_data["goodreads"]["rating"] == 4.6
    finally:
        if os.path.exists(ea_path):
            os.remove(ea_path)

