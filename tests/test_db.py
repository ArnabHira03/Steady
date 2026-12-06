import sqlite3

import pytest

from todo_app import db

V1_TABLES = {"lists", "tasks", "task_lists", "daily_tracking", "list_activations", "app_state"}


def test_fresh_db_migrates_to_version_1(conn):
    assert conn.execute("PRAGMA user_version").fetchone()[0] == 1
    assert len(db.MIGRATIONS) == 1


def test_v1_tables_exist(conn):
    rows = conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
    assert V1_TABLES <= {row["name"] for row in rows}


def test_v1_indexes_exist(conn):
    rows = conn.execute("SELECT name FROM sqlite_master WHERE type = 'index'").fetchall()
    assert {"task_lists_list", "daily_tracking_date"} <= {row["name"] for row in rows}


def test_inbox_and_active_list_seeded(conn):
    lists = conn.execute("SELECT id, name FROM lists").fetchall()
    assert [row["name"] for row in lists] == ["Inbox"]
    active = conn.execute("SELECT value FROM app_state WHERE key = 'active_list_id'").fetchone()
    assert int(active["value"]) == lists[0]["id"]


def test_reopening_is_noop(db_file):
    first = db.connect(db_file)
    first.close()
    second = db.connect(db_file)
    try:
        assert second.execute("PRAGMA user_version").fetchone()[0] == 1
        assert second.execute("SELECT count(*) FROM lists").fetchone()[0] == 1
        assert second.execute("SELECT count(*) FROM app_state").fetchone()[0] == 1
    finally:
        second.close()


def test_migrate_twice_is_noop(conn):
    db.migrate(conn)
    assert conn.execute("PRAGMA user_version").fetchone()[0] == 1
    assert conn.execute("SELECT count(*) FROM lists").fetchone()[0] == 1


def test_connection_settings(conn):
    assert conn.row_factory is sqlite3.Row
    assert conn.isolation_level is None
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    assert conn.execute("PRAGMA busy_timeout").fetchone()[0] == 3000


def test_foreign_keys_enforced(conn):
    with pytest.raises(sqlite3.IntegrityError):
        with db.transaction(conn):
            conn.execute("INSERT INTO task_lists (task_id, list_id) VALUES (999, 999)")


def test_connect_defaults_to_db_path(db_file):
    connection = db.connect()
    try:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 1
    finally:
        connection.close()
    assert db_file.exists()


def test_db_path_env_override_wins(tmp_path, monkeypatch):
    target = tmp_path / "custom" / "nested" / "my.db"
    monkeypatch.setenv("EWW_TODO_DB", str(target))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    assert db.db_path() == target
    assert target.parent.is_dir()


def test_db_path_uses_xdg_when_env_unset(tmp_path, monkeypatch):
    monkeypatch.delenv("EWW_TODO_DB", raising=False)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    expected = tmp_path / "xdg" / "eww-todo" / "todo.db"
    assert db.db_path() == expected
    assert expected.parent.is_dir()


def test_db_path_empty_env_falls_through(tmp_path, monkeypatch):
    monkeypatch.setenv("EWW_TODO_DB", "")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    assert db.db_path() == tmp_path / "xdg" / "eww-todo" / "todo.db"


def test_db_path_home_fallback(tmp_path, monkeypatch):
    monkeypatch.delenv("EWW_TODO_DB", raising=False)
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    expected = tmp_path / "home" / ".local" / "share" / "eww-todo" / "todo.db"
    assert db.db_path() == expected
    assert expected.parent.is_dir()


def test_db_path_empty_xdg_falls_back_to_home(tmp_path, monkeypatch):
    monkeypatch.delenv("EWW_TODO_DB", raising=False)
    monkeypatch.setenv("XDG_DATA_HOME", "")
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    assert db.db_path() == tmp_path / "home" / ".local" / "share" / "eww-todo" / "todo.db"


def test_transaction_commits(conn, db_file):
    with db.transaction(conn) as tx:
        assert tx is conn
        conn.execute("INSERT INTO lists (name) VALUES ('Work')")
    assert not conn.in_transaction
    other = sqlite3.connect(db_file)
    try:
        assert other.execute("SELECT count(*) FROM lists WHERE name = 'Work'").fetchone()[0] == 1
    finally:
        other.close()


def test_transaction_rolls_back_and_reraises(conn):
    with pytest.raises(RuntimeError, match="boom"):
        with db.transaction(conn):
            conn.execute("INSERT INTO lists (name) VALUES ('Work')")
            raise RuntimeError("boom")
    assert not conn.in_transaction
    assert conn.execute("SELECT count(*) FROM lists WHERE name = 'Work'").fetchone()[0] == 0


def test_migration_rolls_back_on_failure(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "MIGRATIONS", ["CREATE TABLE a (x INTEGER);\nCREATE TABLE a (x INTEGER);\n"])
    path = tmp_path / "broken.db"
    with pytest.raises(sqlite3.OperationalError):
        db.connect(path)
    check = sqlite3.connect(path)
    try:
        assert check.execute("PRAGMA user_version").fetchone()[0] == 0
        assert check.execute("SELECT count(*) FROM sqlite_master WHERE name = 'a'").fetchone()[0] == 0
    finally:
        check.close()


def test_pending_migration_applied_on_reopen(db_file, monkeypatch):
    db.connect(db_file).close()
    monkeypatch.setattr(db, "MIGRATIONS", [*db.MIGRATIONS, "CREATE TABLE extra (x INTEGER);\n"])
    connection = db.connect(db_file)
    try:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 2
        assert connection.execute("SELECT count(*) FROM lists").fetchone()[0] == 1
        assert connection.execute("SELECT count(*) FROM sqlite_master WHERE name = 'extra'").fetchone()[0] == 1
    finally:
        connection.close()
