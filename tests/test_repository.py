import pytest

from todo_app import db, repository
from todo_app.repository import (
    DuplicateTitleError,
    InvalidTitleError,
    NotTrackedTodayError,
    Task,
    TaskLockedError,
    TaskNotFoundError,
)


@pytest.fixture
def active(conn, today):
    with db.transaction(conn):
        repository.ensure_active_list_activated(conn, today)
    return conn


def count(conn, table):
    return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def tracking_row(conn, task_id, date):
    row = conn.execute(
        "SELECT is_done FROM daily_tracking WHERE task_id = ? AND date = ?",
        (task_id, date),
    ).fetchone()
    return None if row is None else row[0]


def test_active_list_is_inbox(conn):
    inbox_id = conn.execute("SELECT id FROM lists WHERE name = 'Inbox'").fetchone()[0]
    assert repository.get_active_list_id(conn) == inbox_id


def test_add_and_list(active, today):
    with db.transaction(active):
        first = repository.add_task(active, "Buy milk", today)
        second = repository.add_task(active, "Call mom", today)
    assert first == Task(id=1, title="Buy milk", done=False)
    assert second == Task(id=2, title="Call mom", done=False)
    assert repository.list_tasks(active, today) == [first, second]


def test_list_empty(active, today):
    assert repository.list_tasks(active, today) == []


def test_add_trims_title(active, today):
    task = repository.add_task(active, "   Buy milk \t\n", today)
    assert task.title == "Buy milk"
    assert repository.list_tasks(active, today)[0].title == "Buy milk"


@pytest.mark.parametrize("title", ["", "   ", "\t\n "])
def test_add_rejects_empty_title(active, today, title):
    with pytest.raises(InvalidTitleError) as exc:
        repository.add_task(active, title, today)
    assert str(exc.value) == "title cannot be empty"
    assert count(active, "tasks") == 0


def test_title_length_limit(active, today):
    ok = repository.add_task(active, "a" * 200, today)
    assert len(ok.title) == 200
    with pytest.raises(InvalidTitleError) as exc:
        repository.add_task(active, "b" * 201, today)
    assert str(exc.value) == "title is longer than 200 characters"


def test_title_length_counts_after_trim(active, today):
    task = repository.add_task(active, "  " + "a" * 200 + "  ", today)
    assert len(task.title) == 200


def test_add_rejects_case_insensitive_duplicate(active, today):
    repository.add_task(active, "Buy milk", today)
    with pytest.raises(DuplicateTitleError) as exc:
        repository.add_task(active, "  BUY MILK ", today)
    assert str(exc.value) == 'a task titled "BUY MILK" already exists'
    assert count(active, "tasks") == 1


def test_update_title(active, today):
    task = repository.add_task(active, "Buy milk", today)
    updated = repository.update_task(active, task.id, "  Buy oat milk ", today)
    assert updated == Task(id=task.id, title="Buy oat milk", done=False)
    assert repository.list_tasks(active, today) == [updated]


def test_update_rejects_case_insensitive_duplicate(active, today):
    repository.add_task(active, "Buy milk", today)
    other = repository.add_task(active, "Call mom", today)
    with pytest.raises(DuplicateTitleError) as exc:
        repository.update_task(active, other.id, "buy MILK", today)
    assert str(exc.value) == 'a task titled "buy MILK" already exists'
    assert repository.list_tasks(active, today)[1].title == "Call mom"


def test_update_self_rename_case_only(active, today):
    task = repository.add_task(active, "buy milk", today)
    updated = repository.update_task(active, task.id, "Buy Milk", today)
    assert updated.title == "Buy Milk"
    assert repository.list_tasks(active, today)[0].title == "Buy Milk"


def test_update_rejects_invalid_title(active, today):
    task = repository.add_task(active, "Buy milk", today)
    with pytest.raises(InvalidTitleError) as exc:
        repository.update_task(active, task.id, "   ", today)
    assert str(exc.value) == "title cannot be empty"
    with pytest.raises(InvalidTitleError) as exc:
        repository.update_task(active, task.id, "x" * 201, today)
    assert str(exc.value) == "title is longer than 200 characters"


def test_edit_lock(active, today):
    task = repository.add_task(active, "Buy milk", today)
    repository.toggle_task(active, task.id, today)
    with pytest.raises(TaskLockedError) as exc:
        repository.update_task(active, task.id, "Buy oat milk", today)
    assert str(exc.value) == f"task {task.id} is done; untick it before editing"
    repository.toggle_task(active, task.id, today)
    updated = repository.update_task(active, task.id, "Buy oat milk", today)
    assert updated.title == "Buy oat milk"


def test_edit_lock_checked_before_title_validation(active, today):
    task = repository.add_task(active, "Buy milk", today)
    repository.toggle_task(active, task.id, today)
    with pytest.raises(TaskLockedError):
        repository.update_task(active, task.id, "", today)


def test_toggle(active, today):
    task = repository.add_task(active, "Buy milk", today)
    done = repository.toggle_task(active, task.id, today)
    assert done == Task(id=task.id, title="Buy milk", done=True)
    assert repository.list_tasks(active, today) == [done]
    assert tracking_row(active, task.id, today) == 1
    undone = repository.toggle_task(active, task.id, today)
    assert undone.done is False
    assert tracking_row(active, task.id, today) == 0


def test_delete(active, today):
    first = repository.add_task(active, "Buy milk", today)
    second = repository.add_task(active, "Call mom", today)
    repository.delete_task(active, first.id)
    assert repository.list_tasks(active, today) == [second]


@pytest.mark.parametrize("task_id", [0, 99, -1])
def test_unknown_ids(active, today, task_id):
    with pytest.raises(TaskNotFoundError) as exc:
        repository.update_task(active, task_id, "Anything", today)
    assert str(exc.value) == f"task {task_id} not found"
    with pytest.raises(TaskNotFoundError) as exc:
        repository.toggle_task(active, task_id, today)
    assert str(exc.value) == f"task {task_id} not found"
    with pytest.raises(TaskNotFoundError) as exc:
        repository.delete_task(active, task_id)
    assert str(exc.value) == f"task {task_id} not found"


def test_ids_not_reused(active, today):
    repository.add_task(active, "One", today)
    second = repository.add_task(active, "Two", today)
    repository.delete_task(active, second.id)
    third = repository.add_task(active, "Three", today)
    assert third.id == second.id + 1


def test_daily_reset(active, today, tomorrow):
    task = repository.add_task(active, "Buy milk", today)
    repository.toggle_task(active, task.id, today)
    with db.transaction(active):
        repository.ensure_active_list_activated(active, tomorrow)
    assert repository.list_tasks(active, tomorrow) == [
        Task(id=task.id, title="Buy milk", done=False)
    ]
    assert tracking_row(active, task.id, today) == 1
    assert tracking_row(active, task.id, tomorrow) == 0
    assert repository.list_tasks(active, today)[0].done is True


def test_activation_idempotent(active, today):
    repository.add_task(active, "Buy milk", today)
    repository.add_task(active, "Call mom", today)
    repository.ensure_active_list_activated(active, today)
    before = (count(active, "list_activations"), count(active, "daily_tracking"))
    repository.ensure_active_list_activated(active, today)
    after = (count(active, "list_activations"), count(active, "daily_tracking"))
    assert before == after == (1, 2)


def test_activation_creates_rows_for_existing_tasks(conn, today):
    task = repository.add_task(conn, "Buy milk", today)
    assert tracking_row(conn, task.id, today) is None
    repository.ensure_active_list_activated(conn, today)
    assert tracking_row(conn, task.id, today) == 0


def test_activation_preserves_done_state(active, today):
    task = repository.add_task(active, "Buy milk", today)
    repository.toggle_task(active, task.id, today)
    repository.ensure_active_list_activated(active, today)
    assert tracking_row(active, task.id, today) == 1


def test_task_added_mid_day_gets_row(active, today):
    task = repository.add_task(active, "Buy milk", today)
    assert tracking_row(active, task.id, today) == 0


def test_task_added_before_activation_gets_no_row(conn, today):
    task = repository.add_task(conn, "Buy milk", today)
    assert tracking_row(conn, task.id, today) is None
    assert count(conn, "list_activations") == 0
    with pytest.raises(NotTrackedTodayError):
        repository.toggle_task(conn, task.id, today)


def test_delete_cascades(active, today, tomorrow):
    task = repository.add_task(active, "Buy milk", today)
    repository.toggle_task(active, task.id, today)
    repository.ensure_active_list_activated(active, tomorrow)
    assert count(active, "daily_tracking") == 2
    repository.delete_task(active, task.id)
    assert count(active, "tasks") == 0
    assert count(active, "task_lists") == 0
    assert count(active, "daily_tracking") == 0


def test_toggle_task_in_inactive_list_refused(active, today):
    other_list = active.execute("INSERT INTO lists (name) VALUES ('Work')").lastrowid
    task_id = active.execute("INSERT INTO tasks (title) VALUES ('Ship it')").lastrowid
    active.execute(
        "INSERT INTO task_lists (task_id, list_id) VALUES (?, ?)",
        (task_id, other_list),
    )
    repository.ensure_active_list_activated(active, today)
    with pytest.raises(NotTrackedTodayError) as exc:
        repository.toggle_task(active, task_id, today)
    assert str(exc.value) == f"task {task_id} isn't in a list active today"
    assert repository.list_tasks(active, today) == []


def test_task_in_two_activated_lists_counted_once(active, today):
    task = repository.add_task(active, "Buy milk", today)
    other_list = active.execute("INSERT INTO lists (name) VALUES ('Work')").lastrowid
    active.execute(
        "INSERT INTO task_lists (task_id, list_id) VALUES (?, ?)",
        (task.id, other_list),
    )
    repository.activate_list(active, other_list, today)
    assert count(active, "daily_tracking") == 1
    assert count(active, "list_activations") == 2


def test_errors_roll_back_inside_transaction(active, today):
    repository.add_task(active, "Buy milk", today)
    with pytest.raises(DuplicateTitleError):
        with db.transaction(active):
            repository.add_task(active, "Call mom", today)
            repository.add_task(active, "buy milk", today)
    assert [t.title for t in repository.list_tasks(active, today)] == ["Buy milk"]
