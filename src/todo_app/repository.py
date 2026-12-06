import sqlite3
from dataclasses import dataclass

MAX_TITLE_LENGTH = 200
MAX_LIST_NAME_LENGTH = 40


@dataclass(frozen=True)
class Task:
    id: int
    title: str
    done: bool
    shared: bool = False


@dataclass(frozen=True)
class List:
    id: int
    name: str
    active: bool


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


class InvalidListNameError(TodoError):
    pass


class DuplicateListNameError(TodoError):
    pass


class ListNotFoundError(TodoError):
    pass


class ProtectedListError(TodoError):
    pass


class TaskNotInListError(TodoError):
    pass


class AlreadyInListError(TodoError):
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


def _in_list(conn: sqlite3.Connection, task_id: int, list_id: int) -> bool:
    row = conn.execute(
        "SELECT 1 FROM task_lists WHERE task_id = ? AND list_id = ?",
        (task_id, list_id),
    ).fetchone()
    return row is not None


def _link_task(
    conn: sqlite3.Connection, task_id: int, list_id: int, today: str
) -> None:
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


def _link_count(conn: sqlite3.Connection, task_id: int) -> int:
    return conn.execute(
        "SELECT COUNT(*) FROM task_lists WHERE task_id = ?", (task_id,)
    ).fetchone()[0]


def _delete_orphan_tasks(conn: sqlite3.Connection) -> int:
    orphans = "SELECT id FROM tasks WHERE id NOT IN (SELECT task_id FROM task_lists)"
    conn.execute(f"DELETE FROM daily_tracking WHERE task_id IN ({orphans})")
    return conn.execute(f"DELETE FROM tasks WHERE id IN ({orphans})").rowcount


def add_or_link_task(
    conn: sqlite3.Connection, title: str, today: str
) -> tuple[Task, bool]:
    cleaned = _clean_title(title)
    list_id = get_active_list_id(conn)
    row = conn.execute(
        "SELECT id, title FROM tasks WHERE title = ?", (cleaned,)
    ).fetchone()
    if row is not None:
        task_id, stored = row[0], row[1]
        if _in_list(conn, task_id, list_id):
            raise AlreadyInListError(
                f'a task titled "{cleaned}" is already in this list'
            )
        _link_task(conn, task_id, list_id, today)
        done = bool(_done_today(conn, task_id, today))
        return Task(id=task_id, title=stored, done=done, shared=True), True
    task_id = conn.execute(
        "INSERT INTO tasks (title) VALUES (?)", (cleaned,)
    ).lastrowid
    _link_task(conn, task_id, list_id, today)
    return Task(id=task_id, title=cleaned, done=False), False


def add_task(conn: sqlite3.Connection, title: str, today: str) -> Task:
    return add_or_link_task(conn, title, today)[0]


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


def _credit_list(
    conn: sqlite3.Connection, task_id: int, today: str
) -> int | None:
    list_id = get_active_list_id(conn)
    if _in_list(conn, task_id, list_id):
        return list_id
    return conn.execute(
        "SELECT MIN(tl.list_id) FROM task_lists tl "
        "JOIN list_activations la ON la.list_id = tl.list_id AND la.date = ? "
        "WHERE tl.task_id = ?",
        (today, task_id),
    ).fetchone()[0]


def toggle_task(conn: sqlite3.Connection, task_id: int, today: str) -> Task:
    title = _get_title(conn, task_id)
    done = _done_today(conn, task_id, today)
    if done is None:
        raise NotTrackedTodayError(f"task {task_id} isn't in a list active today")
    new_done = not done
    credit = _credit_list(conn, task_id, today) if new_done else None
    conn.execute(
        "UPDATE daily_tracking SET is_done = ?, ticked_in = ? "
        "WHERE task_id = ? AND date = ?",
        (int(new_done), credit, task_id, today),
    )
    return Task(id=task_id, title=title, done=new_done)


def delete_task(conn: sqlite3.Connection, task_id: int) -> None:
    cursor = conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
    if cursor.rowcount == 0:
        raise TaskNotFoundError(f"task {task_id} not found")


def remove_task(
    conn: sqlite3.Connection, task_id: int, today: str
) -> tuple[Task, bool]:
    title = _get_title(conn, task_id)
    list_id = get_active_list_id(conn)
    cursor = conn.execute(
        "DELETE FROM task_lists WHERE task_id = ? AND list_id = ?",
        (task_id, list_id),
    )
    if cursor.rowcount == 0:
        name = _get_list(conn, list_id).name
        raise TaskNotInListError(f'task {task_id} is not in list "{name}"')
    done = bool(_done_today(conn, task_id, today))
    shared = _link_count(conn, task_id) > 1
    _delete_orphan_tasks(conn)
    exists = conn.execute("SELECT 1 FROM tasks WHERE id = ?", (task_id,)).fetchone()
    deleted = exists is None
    return Task(id=task_id, title=title, done=done, shared=shared), deleted


def list_tasks(conn: sqlite3.Connection, today: str) -> list[Task]:
    rows = conn.execute(
        "SELECT t.id, t.title, COALESCE(d.is_done, 0), "
        "(SELECT COUNT(*) FROM task_lists s WHERE s.task_id = t.id) > 1 "
        "FROM tasks t "
        "JOIN task_lists tl ON tl.task_id = t.id "
        "LEFT JOIN daily_tracking d ON d.task_id = t.id AND d.date = ? "
        "WHERE tl.list_id = ? "
        "ORDER BY t.id",
        (today, get_active_list_id(conn)),
    ).fetchall()
    return [
        Task(id=row[0], title=row[1], done=bool(row[2]), shared=bool(row[3]))
        for row in rows
    ]


def _inbox_id(conn: sqlite3.Connection) -> int:
    return conn.execute("SELECT MIN(id) FROM lists").fetchone()[0]


def _clean_list_name(name: str) -> str:
    cleaned = name.strip()
    if not cleaned:
        raise InvalidListNameError("list name cannot be empty")
    if len(cleaned) > MAX_LIST_NAME_LENGTH:
        raise InvalidListNameError(
            f"list name is longer than {MAX_LIST_NAME_LENGTH} characters"
        )
    return cleaned


def _check_list_unique(
    conn: sqlite3.Connection, name: str, exclude_id: int | None = None
) -> None:
    row = conn.execute(
        "SELECT id FROM lists WHERE name = ? AND id IS NOT ?",
        (name, exclude_id),
    ).fetchone()
    if row is not None:
        raise DuplicateListNameError(f'a list named "{name}" already exists')


def _get_list(conn: sqlite3.Connection, list_id: int) -> List:
    row = conn.execute(
        "SELECT id, name FROM lists WHERE id = ?", (list_id,)
    ).fetchone()
    if row is None:
        raise ListNotFoundError(f"list {list_id} not found")
    return List(
        id=row[0], name=row[1], active=row[0] == get_active_list_id(conn)
    )


def list_lists(conn: sqlite3.Connection) -> list[List]:
    active_id = get_active_list_id(conn)
    rows = conn.execute("SELECT id, name FROM lists ORDER BY id").fetchall()
    return [List(id=row[0], name=row[1], active=row[0] == active_id) for row in rows]


def resolve_list(
    conn: sqlite3.Connection, ref: str, by_id: bool = False
) -> List:
    cleaned = ref.strip()
    row = None
    if not by_id:
        row = conn.execute(
            "SELECT id FROM lists WHERE name = ?", (cleaned,)
        ).fetchone()
    if row is not None:
        return _get_list(conn, row[0])
    if cleaned.isascii() and cleaned.isdigit():
        return _get_list(conn, int(cleaned))
    raise ListNotFoundError(f'list "{cleaned}" not found')


def _deactivate_if_untouched(
    conn: sqlite3.Connection, list_id: int, today: str
) -> None:
    touched = conn.execute(
        "SELECT 1 FROM daily_tracking d "
        "JOIN task_lists tl ON tl.task_id = d.task_id AND tl.list_id = d.ticked_in "
        "WHERE d.ticked_in = ? AND d.date = ? AND d.is_done = 1",
        (list_id, today),
    ).fetchone()
    if touched is not None:
        return
    conn.execute(
        "DELETE FROM list_activations WHERE list_id = ? AND date = ?",
        (list_id, today),
    )
    conn.execute(
        "DELETE FROM daily_tracking WHERE date = ? AND is_done = 0 "
        "AND task_id IN (SELECT task_id FROM task_lists WHERE list_id = ?) "
        "AND task_id NOT IN ("
        "SELECT tl.task_id FROM task_lists tl "
        "JOIN list_activations la ON la.list_id = tl.list_id AND la.date = ? "
        "WHERE tl.list_id != ?)",
        (today, list_id, today, list_id),
    )


def switch_list(conn: sqlite3.Connection, list_id: int, today: str) -> List:
    target = _get_list(conn, list_id)
    if target.active:
        return target
    _deactivate_if_untouched(conn, get_active_list_id(conn), today)
    conn.execute(
        "UPDATE app_state SET value = ? WHERE key = 'active_list_id'",
        (str(list_id),),
    )
    activate_list(conn, list_id, today)
    return List(id=target.id, name=target.name, active=True)


def create_list(conn: sqlite3.Connection, name: str, today: str) -> List:
    cleaned = _clean_list_name(name)
    _check_list_unique(conn, cleaned)
    list_id = conn.execute(
        "INSERT INTO lists (name) VALUES (?)", (cleaned,)
    ).lastrowid
    return switch_list(conn, list_id, today)


def rename_list(conn: sqlite3.Connection, list_id: int, name: str) -> List:
    current = _get_list(conn, list_id)
    cleaned = _clean_list_name(name)
    _check_list_unique(conn, cleaned, exclude_id=list_id)
    conn.execute("UPDATE lists SET name = ? WHERE id = ?", (cleaned, list_id))
    return List(id=current.id, name=cleaned, active=current.active)


def delete_list(
    conn: sqlite3.Connection, list_id: int, today: str
) -> tuple[List, int]:
    target = _get_list(conn, list_id)
    inbox_id = _inbox_id(conn)
    if list_id == inbox_id:
        raise ProtectedListError(
            f'list "{target.name}" is the inbox and cannot be deleted'
        )
    if target.active:
        switch_list(conn, inbox_id, today)
    conn.execute("DELETE FROM task_lists WHERE list_id = ?", (list_id,))
    conn.execute("DELETE FROM list_activations WHERE list_id = ?", (list_id,))
    conn.execute(
        "UPDATE daily_tracking SET ticked_in = NULL WHERE ticked_in = ?", (list_id,)
    )
    conn.execute("DELETE FROM lists WHERE id = ?", (list_id,))
    return target, _delete_orphan_tasks(conn)
