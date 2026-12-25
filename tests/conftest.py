import sqlite3
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


@pytest.fixture
def kb_conn():
    """In-memory database with just the tables the RAG service uses."""
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(
        """
        CREATE TABLE kb_chunks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            topic TEXT NOT NULL,
            content TEXT NOT NULL,
            source_url TEXT NOT NULL,
            last_verified TEXT NOT NULL
        );
        CREATE TABLE chat_cache (
            question_hash TEXT PRIMARY KEY,
            question TEXT NOT NULL,
            answer TEXT NOT NULL,
            citations_json TEXT NOT NULL,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        """
    )
    conn.executemany(
        "INSERT INTO kb_chunks (topic, content, source_url, last_verified) VALUES (?, ?, ?, ?)",
        [
            (
                "migri_funds",
                "Non-EU/EEA students applying for a Finnish residence permit generally need "
                "EUR 9,600 in their own bank account for studies of 1 year or longer, plus "
                "tuition fees if unpaid.",
                "https://migri.fi/en/information-for-students",
                "2026-12-25",
            ),
            (
                "yths_fshs_fee",
                "Higher education degree students pay the FSHS/YTHS healthcare fee to Kela.",
                "https://www.yths.fi/en/",
                "2026-12-25",
            ),
            (
                "hoas_housing",
                "Hoas provides affordable student housing in the Helsinki metropolitan area. "
                "Apply immediately after admission.",
                "https://hoas.fi/en/",
                "2026-12-25",
            ),
        ],
    )
    conn.commit()
    yield conn
    conn.close()
