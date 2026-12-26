import json
import sqlite3

import pytest

from scripts import seed_db

SEED_TO_TABLE = {
    "checklist_items": "checklist_items",
    "deadlines": "deadlines",
    "services": "services",
    "kb_chunks": "kb_chunks",
    "universities": "universities",
    "programmes": "programmes",
}


def _snapshot(db_path):
    conn = sqlite3.connect(db_path)
    try:
        return {
            table: conn.execute(f'SELECT * FROM "{table}" ORDER BY id').fetchall()
            for table in seed_db.CONTENT_TABLES
        }
    finally:
        conn.close()


def test_seed_builds_all_content_tables_from_the_repository_seed_file(tmp_path):
    db_path = tmp_path / "app.db"
    payload = json.loads(seed_db.SEED_PATH.read_text(encoding="utf-8-sig"))

    seed_db.seed(db_path=db_path)

    assert db_path.exists()
    conn = sqlite3.connect(db_path)
    try:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        for seed_key, table in SEED_TO_TABLE.items():
            actual = conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
            assert actual == len(payload[seed_key]), table
        assert conn.execute("SELECT id FROM universities ORDER BY id").fetchall() == [
            (row["id"],) for row in sorted(payload["universities"], key=lambda u: u["id"])
        ]
        assert conn.execute("SELECT COUNT(*) FROM programmes WHERE university_id NOT IN (SELECT id FROM universities)").fetchone()[0] == 0
    finally:
        conn.close()


def test_reseeding_is_idempotent_and_keeps_ids_stable(tmp_path):
    db_path = tmp_path / "app.db"
    seed_db.seed(db_path=db_path)
    first = _snapshot(db_path)

    seed_db.seed(db_path=db_path)
    second = _snapshot(db_path)

    assert first == second
    # Stable IDs matter: checklist ticks are stored by numeric ID in the browser and
    # programme IDs are exposed by the API. Shortlists use stable Studyinfo OIDs instead.
    assert [row[0] for row in second["checklist_items"]] == list(range(1, 13))
    assert [row[0] for row in second["programmes"]] == list(range(1, 932))
    assert [row[0] for row in second["universities"]] == list(range(1, 37))


def test_reseeding_preserves_the_chat_cache(tmp_path):
    db_path = tmp_path / "app.db"
    seed_db.seed(db_path=db_path)
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            "INSERT INTO chat_cache (question_hash, question, answer, citations_json) VALUES (?, ?, ?, ?)",
            ("existing-hash", "Existing question?", "Existing answer", "[]"),
        )
        conn.commit()
    finally:
        conn.close()

    seed_db.seed(db_path=db_path)

    conn = sqlite3.connect(db_path)
    try:
        rows = conn.execute("SELECT question_hash, answer FROM chat_cache").fetchall()
    finally:
        conn.close()
    assert rows == [("existing-hash", "Existing answer")]


def test_failed_seed_rolls_back_and_keeps_previous_content(tmp_path):
    db_path = tmp_path / "app.db"
    seed_db.seed(db_path=db_path)
    before = _snapshot(db_path)

    broken_seed = tmp_path / "broken.json"
    # The first item is valid enough to insert; the second is missing required fields.
    broken_seed.write_text(
        json.dumps(
            {
                "checklist_items": [
                    {
                        "stage": "apply",
                        "title": "Valid first row",
                        "description": "Should be rolled back.",
                        "sort_order": 1,
                        "source_url": "https://example.test/",
                        "last_verified": "2026-12-25",
                    },
                    {"stage": "apply", "title": "Incomplete second row"},
                ]
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(KeyError):
        seed_db.seed(db_path=db_path, seed_path=broken_seed)

    assert _snapshot(db_path) == before


def test_missing_seed_file_fails_before_touching_the_database(tmp_path):
    db_path = tmp_path / "nested" / "app.db"

    with pytest.raises(FileNotFoundError, match="Missing seed file"):
        seed_db.seed(db_path=db_path, seed_path=tmp_path / "does-not-exist.json")

    assert not db_path.exists()


def test_seed_reads_files_with_or_without_a_utf8_bom(tmp_path):
    db_path = tmp_path / "app.db"
    seed_with_bom = tmp_path / "seed-bom.json"
    seed_with_bom.write_text(
        json.dumps(
            {
                "checklist_items": [
                    {
                        "stage": "apply",
                        "title": "Row from BOM file",
                        "description": "Description",
                        "sort_order": 1,
                        "source_url": "https://example.test/",
                        "last_verified": "2026-12-25",
                    }
                ]
            }
        ),
        encoding="utf-8-sig",
    )

    seed_db.seed(db_path=db_path, seed_path=seed_with_bom)

    conn = sqlite3.connect(db_path)
    try:
        assert conn.execute("SELECT title FROM checklist_items").fetchall() == [("Row from BOM file",)]
    finally:
        conn.close()


def test_seed_migrates_the_original_demo_programmes_schema(tmp_path):
    db_path = tmp_path / "legacy.db"
    conn = sqlite3.connect(db_path)
    try:
        conn.executescript(
            """
            CREATE TABLE universities (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL, short_name TEXT NOT NULL, institution_type TEXT NOT NULL,
                city TEXT NOT NULL, website_url TEXT NOT NULL, last_verified TEXT NOT NULL
            );
            CREATE TABLE programmes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                university_id INTEGER NOT NULL REFERENCES universities(id),
                title TEXT NOT NULL, degree_level TEXT NOT NULL,
                language TEXT NOT NULL DEFAULT 'English', field TEXT NOT NULL,
                application_route TEXT NOT NULL, source_url TEXT NOT NULL, last_verified TEXT NOT NULL
            );
            INSERT INTO universities (id, name, short_name, institution_type, city, website_url, last_verified)
            VALUES (1, 'Old demo school', 'OLD', 'uas', 'helsinki', 'https://example.test', '2026-12-25');
            INSERT INTO programmes (university_id, title, degree_level, field, application_route, source_url, last_verified)
            VALUES (1, 'Old demo programme', 'bachelor', 'Demo', 'Joint Application', 'https://example.test', '2026-12-25');
            """
        )
        conn.commit()
    finally:
        conn.close()

    seed_db.seed(db_path=db_path)

    conn = sqlite3.connect(db_path)
    try:
        columns = [row[1] for row in conn.execute("PRAGMA table_info(programmes)")]
        assert set(columns) == seed_db.EXPECTED_PROGRAMME_COLUMNS
        assert "field" not in columns and "application_route" not in columns
        assert conn.execute("SELECT COUNT(*) FROM programmes").fetchone()[0] == 931
        assert conn.execute("SELECT COUNT(*) FROM universities").fetchone()[0] == 36
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        row = conn.execute("SELECT title, description, source_url FROM programmes WHERE oid = ?", ("1.2.246.562.17.00000000000000010027",)).fetchone()
        assert row[0] == "Bachelor of Business Administration, Aviation Business"
        assert row[1] and row[2].startswith("https://opintopolku.fi/konfo/en/toteutus/")
    finally:
        conn.close()
