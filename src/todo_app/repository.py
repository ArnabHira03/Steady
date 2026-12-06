import sqlite3
from dataclasses import dataclass

MAX_TITLE_LENGTH = 200


@dataclass(frozen=True)
class Task:
    id: int
    title: str
    done: bool


class TodoError(Exception):
    pass


class InvalidTitleError(TodoError):
    pass


class DuplicateTitleError(TodoError):
    pass


class TaskNotFoundError(TodoError):
    pass


class TaskLockedError(TodoError):
    pass


class NotTrackedTodayError(TodoError):
    pass


def get_active_list_id(conn: sqlite3.Connection) -> int:
    row = conn.execute(
        "SELECT value FROM app_state WHERE key = 'active_list_id'"
    ).fetchone()
    return int(row[0])


def activate_list(conn: sqlite3.Connection, list_id: int, today: str) -> None:
    conn.execute(
        "INSERT OR IGNORE INTO list_activations (list_id, date) VALUES (?, ?)",
        (list_id, today),
    )
    conn.execute(
        "INSERT OR IGNORE INTO daily_tracking (task_id, date, is_done) "
        "SELECT task_id, ?, 0 FROM task_lists WHERE list_id = ?",
        (today, list_id),
    )


def ensure_active_list_activated(conn: sqlite3.Connection, today: str) -> None:
    activate_list(conn, get_active_list_id(conn), today)


def _clean_title(title: str) -> str:
    cleaned = title.strip()
    if not cleaned:
        raise InvalidTitleError("title cannot be empty")
    if len(cleaned) > MAX_TITLE_LENGTH:
        raise InvalidTitleError(
            f"title is longer than {MAX_TITLE_LENGTH} characters"
        )
    return cleaned


def _check_unique(
    conn: sqlite3.Connection, title: str, exclude_id: int | None = None
) -> None:
    row = conn.execute(
        "SELECT id FROM tasks WHERE title = ? AND id IS NOT ?",
        (title, exclude_id),
    ).fetchone()
    if row is not None:
        raise DuplicateTitleError(f'a task titled "{title}" already exists')


def _get_title(conn: sqlite3.Connection, task_id: int) -> str:
    row = conn.execute(
        "SELECT title FROM tasks WHERE id = ?", (task_id,)
    ).fetchone()
    if row is None:
        raise TaskNotFoundError(f"task {task_id} not found")
    return row[0]


def _done_today(
    conn: sqlite3.Connection, task_id: int, today: str
) -> bool | None:
    row = conn.execute(
        "SELECT is_done FROM daily_tracking WHERE task_id = ? AND date = ?",
        (task_id, today),
    ).fetchone()
    if row is None:
        return None
    return bool(row[0])


def _is_activated(conn: sqlite3.Connection, list_id: int, today: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM list_activations WHERE list_id = ? AND date = ?",
        (list_id, today),
    ).fetchone()
    return row is not None


def add_task(conn: sqlite3.Connection, title: str, today: str) -> Task:
    cleaned = _clean_title(title)
    _check_unique(conn, cleaned)
    task_id = conn.execute(
        "INSERT INTO tasks (title) VALUES (?)", (cleaned,)
    ).lastrowid
    list_id = get_active_list_id(conn)
    conn.execute(
        "INSERT INTO task_lists (task_id, list_id) VALUES (?, ?)",
        (task_id, list_id),
    )
    if _is_activated(conn, list_id, today):
        conn.execute(
            "INSERT OR IGNORE INTO daily_tracking (task_id, date, is_done) "
            "VALUES (?, ?, 0)",
            (task_id, today),
        )
    return Task(id=task_id, title=cleaned, done=False)


def update_task(
    conn: sqlite3.Connection, task_id: int, title: str, today: str
) -> Task:
    _get_title(conn, task_id)
    done = _done_today(conn, task_id, today)
    if done:
        raise TaskLockedError(f"task {task_id} is done; untick it before editing")
    cleaned = _clean_title(title)
    _check_unique(conn, cleaned, exclude_id=task_id)
    conn.execute("UPDATE tasks SET title = ? WHERE id = ?", (cleaned, task_id))
    return Task(id=task_id, title=cleaned, done=bool(done))


def toggle_task(conn: sqlite3.Connection, task_id: int, today: str) -> Task:
    title = _get_title(conn, task_id)
    done = _done_today(conn, task_id, today)
    if done is None:
        raise NotTrackedTodayError(f"task {task_id} isn't in a list active today")
    new_done = not done
    conn.execute(
        "UPDATE daily_tracking SET is_done = ? WHERE task_id = ? AND date = ?",
        (int(new_done), task_id, today),
    )
    return Task(id=task_id, title=title, done=new_done)


def delete_task(conn: sqlite3.Connection, task_id: int) -> None:
    cursor = conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
    if cursor.rowcount == 0:
        raise TaskNotFoundError(f"task {task_id} not found")


def list_tasks(conn: sqlite3.Connection, today: str) -> list[Task]:
    rows = conn.execute(
        "SELECT t.id, t.title, COALESCE(d.is_done, 0) "
        "FROM tasks t "
        "JOIN task_lists tl ON tl.task_id = t.id "
        "LEFT JOIN daily_tracking d ON d.task_id = t.id AND d.date = ? "
        "WHERE tl.list_id = ? "
        "ORDER BY t.id",
        (today, get_active_list_id(conn)),
    ).fetchall()
    return [Task(id=row[0], title=row[1], done=bool(row[2])) for row in rows]
