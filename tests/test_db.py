import shutil
import sqlite3

import pytest

from todo_app import db, repository

TODAY = "2026-01-15"

V1_TABLES = {"lists", "tasks", "task_lists", "daily_tracking", "list_activations", "app_state"}


def test_fresh_db_migrates_to_version_2(conn):
    assert conn.execute("PRAGMA user_version").fetchone()[0] == 2
    assert len(db.MIGRATIONS) == 2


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
        assert second.execute("PRAGMA user_version").fetchone()[0] == 2
        assert second.execute("SELECT count(*) FROM lists").fetchone()[0] == 1
        assert second.execute("SELECT count(*) FROM app_state").fetchone()[0] == 1
    finally:
        second.close()


def test_migrate_twice_is_noop(conn):
    db.migrate(conn)
    assert conn.execute("PRAGMA user_version").fetchone()[0] == 2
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
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 2
    finally:
        connection.close()
    assert db_file.exists()


def test_db_path_env_override_wins(tmp_path, monkeypatch):
    target = tmp_path / "custom" / "nested" / "my.db"
    monkeypatch.setenv("STEADY_DB", str(target))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    assert db.db_path() == target
    assert target.parent.is_dir()
    assert not (tmp_path / "xdg" / "steady").exists()


def test_db_path_uses_xdg_when_env_unset(tmp_path, monkeypatch):
    monkeypatch.delenv("STEADY_DB", raising=False)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    expected = tmp_path / "xdg" / "steady" / "steady.db"
    assert db.db_path() == expected
    assert expected.parent.is_dir()


def test_db_path_empty_env_falls_through(tmp_path, monkeypatch):
    monkeypatch.setenv("STEADY_DB", "")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    assert db.db_path() == tmp_path / "xdg" / "steady" / "steady.db"


def test_db_path_home_fallback(tmp_path, monkeypatch):
    monkeypatch.delenv("STEADY_DB", raising=False)
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    expected = tmp_path / "home" / ".local" / "share" / "steady" / "steady.db"
    assert db.db_path() == expected
    assert expected.parent.is_dir()


def test_db_path_empty_xdg_falls_back_to_home(tmp_path, monkeypatch):
    monkeypatch.delenv("STEADY_DB", raising=False)
    monkeypatch.setenv("XDG_DATA_HOME", "")
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    assert db.db_path() == tmp_path / "home" / ".local" / "share" / "steady" / "steady.db"


def test_legacy_env_var_is_ignored(tmp_path, monkeypatch):
    monkeypatch.delenv("STEADY_DB", raising=False)
    monkeypatch.setenv("EWW_TODO_DB", str(tmp_path / "old.db"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    assert db.db_path() == tmp_path / "xdg" / "steady" / "steady.db"


@pytest.fixture
def data_home(tmp_path, monkeypatch):
    home = tmp_path / "xdg"
    monkeypatch.delenv("STEADY_DB", raising=False)
    monkeypatch.setenv("XDG_DATA_HOME", str(home))
    return home


def seed_task(path, title):
    connection = db.connect(path)
    try:
        with db.transaction(connection):
            repository.add_task(connection, title, TODAY)
    finally:
        connection.close()


def task_titles(path):
    connection = db.connect(path)
    try:
        return [task.title for task in repository.list_tasks(connection, TODAY)]
    finally:
        connection.close()


def test_fresh_install_creates_steady_dir(data_home):
    path = db.db_path()
    assert path == data_home / "steady" / "steady.db"
    assert path.parent.is_dir()
    assert not path.exists()
    assert not (data_home / "eww-todo").exists()


def test_legacy_db_is_moved_and_data_survives(data_home):
    legacy_dir = data_home / "eww-todo"
    legacy_dir.mkdir(parents=True)
    seed_task(legacy_dir / "todo.db", "Water plants")
    path = db.db_path()
    assert path == data_home / "steady" / "steady.db"
    assert path.exists()
    assert not (legacy_dir / "todo.db").exists()
    assert task_titles(db.db_path()) == ["Water plants"]


def test_legacy_wal_and_shm_are_moved(data_home, tmp_path):
    source_dir = tmp_path / "source"
    source_dir.mkdir()
    source = source_dir / "todo.db"
    connection = db.connect(source)
    try:
        connection.execute("PRAGMA wal_autocheckpoint = 0")
        with db.transaction(connection):
            repository.add_task(connection, "Only in wal", TODAY)
        legacy_dir = data_home / "eww-todo"
        legacy_dir.mkdir(parents=True)
        for name in ("todo.db", "todo.db-wal", "todo.db-shm"):
            shutil.copyfile(source_dir / name, legacy_dir / name)
    finally:
        connection.close()
    path = db.db_path()
    for suffix in ("", "-wal", "-shm"):
        assert not (legacy_dir / f"todo.db{suffix}").exists()
        assert path.with_name(f"steady.db{suffix}").exists()
    assert task_titles(path) == ["Only in wal"]


def test_empty_legacy_dir_is_removed(data_home):
    legacy_dir = data_home / "eww-todo"
    legacy_dir.mkdir(parents=True)
    seed_task(legacy_dir / "todo.db", "a")
    db.db_path()
    assert not legacy_dir.exists()


def test_legacy_dir_with_other_files_is_kept(data_home):
    legacy_dir = data_home / "eww-todo"
    legacy_dir.mkdir(parents=True)
    seed_task(legacy_dir / "todo.db", "a")
    (legacy_dir / "notes.txt").write_text("keep me")
    db.db_path()
    assert legacy_dir.is_dir()
    assert (legacy_dir / "notes.txt").read_text() == "keep me"
    assert not (legacy_dir / "todo.db").exists()


def test_no_migration_when_new_db_exists(data_home):
    legacy_dir = data_home / "eww-todo"
    legacy_dir.mkdir(parents=True)
    seed_task(legacy_dir / "todo.db", "old")
    (legacy_dir / "todo.db-wal").write_bytes(b"wal")
    (legacy_dir / "todo.db-shm").write_bytes(b"shm")
    new_dir = data_home / "steady"
    new_dir.mkdir(parents=True)
    seed_task(new_dir / "steady.db", "new")
    legacy_bytes = (legacy_dir / "todo.db").read_bytes()
    path = db.db_path()
    assert (legacy_dir / "todo.db").read_bytes() == legacy_bytes
    assert (legacy_dir / "todo.db-wal").read_bytes() == b"wal"
    assert (legacy_dir / "todo.db-shm").read_bytes() == b"shm"
    assert task_titles(path) == ["new"]


def test_no_migration_when_steady_db_set(data_home, tmp_path, monkeypatch):
    legacy_dir = data_home / "eww-todo"
    legacy_dir.mkdir(parents=True)
    seed_task(legacy_dir / "todo.db", "old")
    target = tmp_path / "custom" / "my.db"
    monkeypatch.setenv("STEADY_DB", str(target))
    assert db.db_path() == target
    assert (legacy_dir / "todo.db").exists()
    assert not target.exists()
    assert not (data_home / "steady").exists()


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
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 3
        assert connection.execute("SELECT count(*) FROM lists").fetchone()[0] == 1
        assert connection.execute("SELECT count(*) FROM sqlite_master WHERE name = 'extra'").fetchone()[0] == 1
    finally:
        connection.close()


def test_ticked_in_column_and_foreign_key(conn):
    columns = {row["name"]: row for row in conn.execute("PRAGMA table_info(daily_tracking)")}
    assert columns["ticked_in"]["type"] == "INTEGER"
    assert columns["ticked_in"]["dflt_value"] is None
    assert columns["ticked_in"]["notnull"] == 0
    keys = [
        (row["table"], row["from"], row["to"], row["on_delete"])
        for row in conn.execute("PRAGMA foreign_key_list(daily_tracking)")
    ]
    assert ("lists", "ticked_in", "id", "SET NULL") in keys


def build_v1(path):
    raw = sqlite3.connect(path)
    for statement in db._statements(db.MIGRATIONS[0]):
        raw.execute(statement)
    raw.execute("PRAGMA user_version = 1")
    raw.commit()
    return raw


def test_v1_db_upgrades_with_backfill(tmp_path):
    path = tmp_path / "v1.db"
    raw = build_v1(path)
    raw.executescript(
        """
        INSERT INTO lists (name) VALUES ('Work'), ('Home');
        INSERT INTO tasks (title) VALUES ('a'), ('b'), ('c'), ('d');
        INSERT INTO task_lists VALUES (1, 1), (1, 2), (2, 3), (3, 2), (3, 3), (4, 1);
        INSERT INTO list_activations VALUES (2, 'D1'), (3, 'D1'), (1, 'D2');
        INSERT INTO daily_tracking (task_id, date, is_done) VALUES
          (1, 'D1', 1), (1, 'D2', 1), (2, 'D2', 1), (3, 'D1', 1), (4, 'D1', 0), (4, 'D2', 0);
        """
    )
    raw.close()
    connection = db.connect(path)
    try:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 2
        rows = connection.execute(
            "SELECT task_id, date, is_done, ticked_in FROM daily_tracking ORDER BY task_id, date"
        ).fetchall()
        assert [tuple(row) for row in rows] == [
            (1, "D1", 1, 2),
            (1, "D2", 1, 1),
            (2, "D2", 1, None),
            (3, "D1", 1, 2),
            (4, "D1", 0, None),
            (4, "D2", 0, None),
        ]
        assert connection.execute("SELECT count(*) FROM lists").fetchone()[0] == 3
        assert connection.execute("SELECT count(*) FROM task_lists").fetchone()[0] == 6
        assert connection.execute("SELECT count(*) FROM list_activations").fetchone()[0] == 3
    finally:
        connection.close()


def test_empty_v1_db_upgrades(tmp_path):
    path = tmp_path / "v1.db"
    build_v1(path).close()
    connection = db.connect(path)
    try:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 2
        assert connection.execute("SELECT name FROM lists").fetchall()[0][0] == "Inbox"
        assert "ticked_in" in {row["name"] for row in connection.execute("PRAGMA table_info(daily_tracking)")}
    finally:
        connection.close()
