import sqlite3

import pytest

from app import main as main_module
from scripts.seed_db import seed


@pytest.fixture
def db_path(tmp_path, monkeypatch):
    path = tmp_path / "connection-test.db"
    seed(db_path=path)
    monkeypatch.setattr(main_module, "DB_PATH", path)
    return path


def test_get_conn_commits_on_success_and_closes(db_path):
    with main_module.get_conn() as conn:
        assert conn.row_factory is sqlite3.Row
        conn.execute(
            "INSERT INTO chat_cache (question_hash, question, answer, citations_json) VALUES (?, ?, ?, ?)",
            ("commit-me", "Q?", "A", "[]"),
        )

    with pytest.raises(sqlite3.ProgrammingError):
        conn.execute("SELECT 1")

    check = sqlite3.connect(db_path)
    try:
        assert check.execute("SELECT answer FROM chat_cache WHERE question_hash = 'commit-me'").fetchone() == ("A",)
    finally:
        check.close()


def test_get_conn_rolls_back_and_closes_on_error(db_path):
    with pytest.raises(RuntimeError, match="boom"):
        with main_module.get_conn() as conn:
            conn.execute(
                "INSERT INTO chat_cache (question_hash, question, answer, citations_json) VALUES (?, ?, ?, ?)",
                ("roll-me-back", "Q?", "A", "[]"),
            )
            raise RuntimeError("boom")

    with pytest.raises(sqlite3.ProgrammingError):
        conn.execute("SELECT 1")

    check = sqlite3.connect(db_path)
    try:
        assert check.execute("SELECT COUNT(*) FROM chat_cache WHERE question_hash = 'roll-me-back'").fetchone()[0] == 0
    finally:
        check.close()
