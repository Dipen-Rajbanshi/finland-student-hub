import json
import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DB_PATH = BASE_DIR / "data" / "app.db"
SEED_PATH = BASE_DIR / "data" / "seed_content.json"

# Child tables first so deletes are safe when foreign keys are enforced.
CONTENT_TABLES = (
    "programmes",
    "universities",
    "checklist_items",
    "deadlines",
    "services",
    "kb_chunks",
)

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS checklist_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    stage TEXT NOT NULL,
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    residency_scope TEXT DEFAULT 'all',
    city_scope TEXT DEFAULT 'all',
    sort_order INTEGER NOT NULL,
    source_url TEXT NOT NULL,
    last_verified TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS deadlines (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    stage TEXT NOT NULL,
    label TEXT NOT NULL,
    start_date TEXT,
    end_date TEXT,
    residency_scope TEXT DEFAULT 'all',
    source_url TEXT NOT NULL,
    last_verified TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS services (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    category TEXT NOT NULL,
    summary TEXT NOT NULL,
    phone TEXT,
    website_url TEXT NOT NULL,
    city_scope TEXT DEFAULT 'all',
    last_verified TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS kb_chunks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    topic TEXT NOT NULL,
    content TEXT NOT NULL,
    source_url TEXT NOT NULL,
    last_verified TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS chat_cache (
    question_hash TEXT PRIMARY KEY,
    question TEXT NOT NULL,
    answer TEXT NOT NULL,
    citations_json TEXT NOT NULL,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS universities (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    short_name TEXT NOT NULL,
    institution_type TEXT NOT NULL,
    city TEXT NOT NULL,
    website_url TEXT NOT NULL,
    last_verified TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS programmes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    oid TEXT NOT NULL UNIQUE,
    university_id INTEGER NOT NULL REFERENCES universities(id),
    title TEXT NOT NULL,
    degree_level TEXT NOT NULL,
    credits INTEGER,
    duration_months INTEGER,
    description TEXT NOT NULL,
    details_json TEXT NOT NULL DEFAULT '{}',
    source_url TEXT NOT NULL,
    last_verified TEXT NOT NULL
);
"""

EXPECTED_PROGRAMME_COLUMNS = {
    "id", "oid", "university_id", "title", "degree_level", "credits",
    "duration_months", "description", "details_json", "source_url", "last_verified",
}


def _migrate_programmes_table(conn: sqlite3.Connection) -> None:
    """Replace the original demo-only programmes table with the catalogue schema."""
    columns = {row[1] for row in conn.execute("PRAGMA table_info(programmes)")}
    if columns == EXPECTED_PROGRAMME_COLUMNS:
        return
    # programmes is generated content rebuilt from seed_content.json on every run.
    conn.execute("DROP TABLE programmes")
    conn.execute(
        """
        CREATE TABLE programmes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            oid TEXT NOT NULL UNIQUE,
            university_id INTEGER NOT NULL REFERENCES universities(id),
            title TEXT NOT NULL,
            degree_level TEXT NOT NULL,
            credits INTEGER,
            duration_months INTEGER,
            description TEXT NOT NULL,
            details_json TEXT NOT NULL DEFAULT '{}',
            source_url TEXT NOT NULL,
            last_verified TEXT NOT NULL
        )
        """
    )
    conn.commit()


def seed(db_path: Path = DB_PATH, seed_path: Path = SEED_PATH) -> None:
    """Rebuild all content tables from seed_path in one transaction.

    chat_cache is deliberately preserved. Cached answers are keyed by a
    fingerprint of kb_chunks, so entries tied to old content stop matching and
    entries for unchanged content stay valid.
    """
    if not seed_path.exists():
        raise FileNotFoundError(f"Missing seed file: {seed_path}")
    payload = json.loads(seed_path.read_text(encoding="utf-8-sig"))
    db_path.parent.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(db_path)
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.executescript(SCHEMA_SQL)
        _migrate_programmes_table(conn)

        # The connection context manager commits on success and rolls back on error.
        with conn:
            for tbl in CONTENT_TABLES:
                conn.execute(f'DELETE FROM "{tbl}"')
            # Restart AUTOINCREMENT counters so every seed produces the same IDs.
            placeholders = ", ".join("?" for _ in CONTENT_TABLES)
            conn.execute(f"DELETE FROM sqlite_sequence WHERE name IN ({placeholders})", CONTENT_TABLES)

            for item in payload.get("checklist_items", []):
                conn.execute(
                    "INSERT INTO checklist_items (stage, title, description, residency_scope, city_scope, sort_order, source_url, last_verified) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (item["stage"], item["title"], item["description"], item.get("residency_scope", "all"), item.get("city_scope", "all"), item["sort_order"], item["source_url"], item["last_verified"]),
                )
            for d in payload.get("deadlines", []):
                conn.execute(
                    "INSERT INTO deadlines (stage, label, start_date, end_date, residency_scope, source_url, last_verified) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (d["stage"], d["label"], d.get("start_date"), d.get("end_date"), d.get("residency_scope", "all"), d["source_url"], d["last_verified"]),
                )
            for s in payload.get("services", []):
                conn.execute(
                    "INSERT INTO services (name, category, summary, phone, website_url, city_scope, last_verified) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (s["name"], s["category"], s["summary"], s.get("phone"), s["website_url"], s.get("city_scope", "all"), s["last_verified"]),
                )
            for c in payload.get("kb_chunks", []):
                conn.execute(
                    "INSERT INTO kb_chunks (topic, content, source_url, last_verified) VALUES (?, ?, ?, ?)",
                    (c["topic"], c["content"], c["source_url"], c["last_verified"]),
                )
            for u in payload.get("universities", []):
                conn.execute(
                    "INSERT INTO universities (id, name, short_name, institution_type, city, website_url, last_verified) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (u["id"], u["name"], u["short_name"], u["institution_type"], u["city"], u["website_url"], u["last_verified"]),
                )
            for p in payload.get("programmes", []):
                conn.execute(
                    "INSERT INTO programmes (oid, university_id, title, degree_level, credits, duration_months, description, details_json, source_url, last_verified) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (p["oid"], p["university_id"], p["title"], p["degree_level"], p.get("credits"), p.get("duration_months"), p["description"], json.dumps(p.get("details") or {}, ensure_ascii=False), p["source_url"], p["last_verified"]),
                )
    finally:
        conn.close()
    print(f"Seeded {db_path}")


if __name__ == "__main__":
    seed()
