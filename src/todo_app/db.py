import os
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

MIGRATIONS: list[str] = [
    """
CREATE TABLE lists (
  id   INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL UNIQUE COLLATE NOCASE
);
CREATE TABLE tasks (
  id    INTEGER PRIMARY KEY AUTOINCREMENT,
  title TEXT NOT NULL UNIQUE COLLATE NOCASE
        CHECK (length(title) BETWEEN 1 AND 200)
);
CREATE TABLE task_lists (
  task_id INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
  list_id INTEGER NOT NULL REFERENCES lists(id) ON DELETE CASCADE,
  PRIMARY KEY (task_id, list_id)
);
CREATE INDEX task_lists_list ON task_lists(list_id);
CREATE TABLE daily_tracking (
  task_id INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
  date    TEXT    NOT NULL,
  is_done INTEGER NOT NULL DEFAULT 0 CHECK (is_done IN (0,1)),
  PRIMARY KEY (task_id, date)
);
CREATE INDEX daily_tracking_date ON daily_tracking(date);
CREATE TABLE list_activations (
  list_id INTEGER NOT NULL REFERENCES lists(id) ON DELETE CASCADE,
  date    TEXT    NOT NULL,
  PRIMARY KEY (list_id, date)
);
CREATE TABLE app_state (
  key   TEXT PRIMARY KEY,
  value TEXT NOT NULL
);
INSERT INTO lists (name) VALUES ('Inbox');
INSERT INTO app_state VALUES ('active_list_id', (SELECT id FROM lists WHERE name = 'Inbox'));
""",
    """
ALTER TABLE daily_tracking ADD COLUMN ticked_in INTEGER REFERENCES lists(id) ON DELETE SET NULL;
UPDATE daily_tracking SET ticked_in = (
  SELECT MIN(tl.list_id) FROM task_lists tl
  JOIN list_activations la ON la.list_id = tl.list_id AND la.date = daily_tracking.date
  WHERE tl.task_id = daily_tracking.task_id
) WHERE is_done = 1;
""",
]


def db_path() -> Path:
    override = os.environ.get("STEADY_DB")
    if override:
        path = Path(override)
        path.parent.mkdir(parents=True, exist_ok=True)
        return path
    xdg = os.environ.get("XDG_DATA_HOME")
    base = Path(xdg) if xdg else Path.home() / ".local" / "share"
    path = base / "steady" / "steady.db"
    path.parent.mkdir(parents=True, exist_ok=True)
    _migrate_legacy(base / "eww-todo", path)
    return path


def _migrate_legacy(legacy_dir: Path, path: Path) -> None:
    legacy = legacy_dir / "todo.db"
    if path.exists() or not legacy.exists():
        return
    for suffix in ("-wal", "-shm", ""):
        source = legacy_dir / f"todo.db{suffix}"
        if source.exists():
            source.replace(path.with_name(f"steady.db{suffix}"))
    try:
        legacy_dir.rmdir()
    except OSError:
        pass


def _statements(script: str) -> list[str]:
    statements = []
    buffer = ""
    for line in script.splitlines(keepends=True):
        buffer += line
        if sqlite3.complete_statement(buffer):
            statements.append(buffer.strip())
            buffer = ""
    if buffer.strip():
        raise ValueError(f"incomplete SQL statement: {buffer.strip()}")
    return statements


@contextmanager
def transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")


def _user_version(conn: sqlite3.Connection) -> int:
    return conn.execute("PRAGMA user_version").fetchone()[0]


def migrate(conn: sqlite3.Connection) -> None:
    if _user_version(conn) >= len(MIGRATIONS):
        return
    for number, script in enumerate(MIGRATIONS, start=1):
        with transaction(conn):
            if _user_version(conn) >= number:
                continue
            for statement in _statements(script):
                conn.execute(statement)
            conn.execute(f"PRAGMA user_version = {number}")


def connect(path: Path | str | None = None) -> sqlite3.Connection:
    if path is None:
        path = db_path()
    conn = sqlite3.connect(path, isolation_level=None)
    try:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA busy_timeout = 3000")
        conn.execute("PRAGMA journal_mode = WAL")
        migrate(conn)
    except BaseException:
        conn.close()
        raise
    return conn
