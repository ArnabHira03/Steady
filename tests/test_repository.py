import pytest

from todo_app import db, repository
from todo_app.repository import (
    AlreadyInListError,
    DuplicateListNameError,
    DuplicateTitleError,
    InvalidListNameError,
    InvalidTitleError,
    List,
    ListNotFoundError,
    NotTrackedTodayError,
    ProtectedListError,
    Task,
    TaskLockedError,
    TaskNotFoundError,
    TaskNotInListError,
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
    with pytest.raises(AlreadyInListError) as exc:
        repository.add_task(active, "  BUY MILK ", today)
    assert str(exc.value) == 'a task titled "BUY MILK" is already in this list'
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
    with pytest.raises(AlreadyInListError), db.transaction(active):
        repository.add_task(active, "Call mom", today)
        repository.add_task(active, "buy milk", today)
    assert [t.title for t in repository.list_tasks(active, today)] == ["Buy milk"]


def activations(conn):
    return conn.execute(
        "SELECT list_id, date FROM list_activations ORDER BY list_id, date"
    ).fetchall()


def activation_set(conn):
    return {tuple(row) for row in activations(conn)}


def links(conn):
    return {
        tuple(row)
        for row in conn.execute("SELECT task_id, list_id FROM task_lists").fetchall()
    }


def test_task_shared_defaults_false():
    task = Task(1, "Buy milk", False)
    assert task.shared is False
    assert task == Task(id=1, title="Buy milk", done=False, shared=False)


def test_list_lists_initial(active):
    assert repository.list_lists(active) == [List(id=1, name="Inbox", active=True)]


def test_create_list_switches_and_activates(active, today):
    created = repository.create_list(active, "  Workday ", today)
    assert created == List(id=2, name="Workday", active=True)
    assert repository.get_active_list_id(active) == 2
    assert (2, today) in activation_set(active)
    assert repository.list_lists(active) == [
        List(id=1, name="Inbox", active=False),
        List(id=2, name="Workday", active=True),
    ]


def test_lists_ordered_by_id(active, today):
    repository.create_list(active, "Zeta", today)
    repository.create_list(active, "Alpha", today)
    assert [l.name for l in repository.list_lists(active)] == ["Inbox", "Zeta", "Alpha"]


@pytest.mark.parametrize("name", ["", "   ", "\t\n "])
def test_list_name_cannot_be_empty(active, today, name):
    with pytest.raises(InvalidListNameError) as exc:
        repository.create_list(active, name, today)
    assert str(exc.value) == "list name cannot be empty"
    assert count(active, "lists") == 1


def test_list_name_length_limit(active, today):
    assert repository.MAX_LIST_NAME_LENGTH == 40
    ok = repository.create_list(active, "  " + "a" * 40 + "  ", today)
    assert ok.name == "a" * 40
    with pytest.raises(InvalidListNameError) as exc:
        repository.create_list(active, "b" * 41, today)
    assert str(exc.value) == "list name is longer than 40 characters"
    with pytest.raises(InvalidListNameError):
        repository.rename_list(active, ok.id, "c" * 41)


def test_list_name_unique_ignoring_case(active, today):
    repository.create_list(active, "Workday", today)
    with pytest.raises(DuplicateListNameError) as exc:
        repository.create_list(active, " WORKDAY ", today)
    assert str(exc.value) == 'a list named "WORKDAY" already exists'
    with pytest.raises(DuplicateListNameError):
        repository.create_list(active, "inbox", today)
    assert count(active, "lists") == 2


def test_rename_list(active, today):
    created = repository.create_list(active, "Workday", today)
    renamed = repository.rename_list(active, created.id, "  Office ")
    assert renamed == List(id=created.id, name="Office", active=True)
    assert repository.list_lists(active)[1].name == "Office"


def test_rename_inactive_list_keeps_active_false(active, today):
    created = repository.create_list(active, "Workday", today)
    repository.switch_list(active, 1, today)
    assert repository.rename_list(active, created.id, "Office").active is False


def test_rename_own_name_case_change_allowed(active, today):
    created = repository.create_list(active, "workday", today)
    assert repository.rename_list(active, created.id, "WorkDay").name == "WorkDay"
    assert repository.rename_list(active, created.id, "WorkDay").name == "WorkDay"


def test_rename_to_other_list_name_refused(active, today):
    created = repository.create_list(active, "Workday", today)
    with pytest.raises(DuplicateListNameError) as exc:
        repository.rename_list(active, created.id, "INBOX")
    assert str(exc.value) == 'a list named "INBOX" already exists'
    assert repository.list_lists(active)[1].name == "Workday"


def test_rename_validates_name(active, today):
    created = repository.create_list(active, "Workday", today)
    with pytest.raises(InvalidListNameError):
        repository.rename_list(active, created.id, "   ")


def test_rename_unknown_list(active):
    with pytest.raises(ListNotFoundError) as exc:
        repository.rename_list(active, 99, "Office")
    assert str(exc.value) == "list 99 not found"


def test_inbox_can_be_renamed_and_stays_protected(active, today):
    renamed = repository.rename_list(active, 1, "Home")
    assert renamed == List(id=1, name="Home", active=True)
    with pytest.raises(ProtectedListError) as exc:
        repository.delete_list(active, 1, today)
    assert str(exc.value) == 'list "Home" is the inbox and cannot be deleted'
    other = repository.create_list(active, "Inbox", today)
    deleted, _ = repository.delete_list(active, other.id, today)
    assert deleted.name == "Inbox"
    assert repository.list_lists(active) == [List(id=1, name="Home", active=True)]


def test_inbox_cannot_be_deleted(active, today):
    repository.add_task(active, "Buy milk", today)
    with pytest.raises(ProtectedListError) as exc:
        repository.delete_list(active, 1, today)
    assert str(exc.value) == 'list "Inbox" is the inbox and cannot be deleted'
    assert count(active, "lists") == 1
    assert count(active, "tasks") == 1


def test_resolve_by_name_ignoring_case(active, today):
    repository.create_list(active, "Workday", today)
    assert repository.resolve_list(active, "  wORKDAY ") == List(2, "Workday", True)
    assert repository.resolve_list(active, "inbox") == List(1, "Inbox", False)


def test_resolve_by_id(active, today):
    repository.create_list(active, "Workday", today)
    assert repository.resolve_list(active, "2") == List(2, "Workday", True)
    assert repository.resolve_list(active, "1").name == "Inbox"


def test_resolve_name_before_id(active, today):
    repository.create_list(active, "Workday", today)
    named_two = repository.create_list(active, "2", today)
    assert named_two.id == 3
    assert repository.resolve_list(active, "2").id == 3
    assert repository.resolve_list(active, "3").id == 3
    assert repository.resolve_list(active, "1").id == 1


@pytest.mark.parametrize(
    ("ref", "message"),
    [
        ("Nope", 'list "Nope" not found'),
        ("99", "list 99 not found"),
        ("-1", 'list "-1" not found'),
        ("", 'list "" not found'),
    ],
)
def test_resolve_unknown(active, ref, message):
    with pytest.raises(ListNotFoundError) as exc:
        repository.resolve_list(active, ref)
    assert str(exc.value) == message


def test_switch_to_active_list_is_noop(active, today):
    repository.add_task(active, "Buy milk", today)
    before = (activations(active), count(active, "daily_tracking"))
    result = repository.switch_list(active, 1, today)
    assert result == List(id=1, name="Inbox", active=True)
    assert (activations(active), count(active, "daily_tracking")) == before
    assert before[1] == 1


def test_switch_unknown_list(active, today):
    with pytest.raises(ListNotFoundError):
        repository.switch_list(active, 42, today)
    assert repository.get_active_list_id(active) == 1


def test_switch_sets_active_and_lists_tasks(active, today):
    inbox_task = repository.add_task(active, "Buy milk", today)
    repository.create_list(active, "Workday", today)
    work_task = repository.add_task(active, "Ship it", today)
    assert repository.list_tasks(active, today) == [work_task]
    switched = repository.switch_list(active, 1, today)
    assert switched == List(id=1, name="Inbox", active=True)
    assert repository.get_active_list_id(active) == 1
    assert repository.list_tasks(active, today) == [inbox_task]
    assert tracking_row(active, inbox_task.id, today) == 0


def test_d6_untouched_list_is_cleaned_on_switch(active, today):
    first = repository.add_task(active, "Buy milk", today)
    second = repository.add_task(active, "Call mom", today)
    assert (1, today) in activation_set(active)
    repository.create_list(active, "Workday", today)
    assert activation_set(active) == {(2, today)}
    assert tracking_row(active, first.id, today) is None
    assert tracking_row(active, second.id, today) is None
    assert count(active, "tasks") == 2


def test_d6_touched_list_keeps_its_rows(active, today):
    first = repository.add_task(active, "Buy milk", today)
    second = repository.add_task(active, "Call mom", today)
    repository.toggle_task(active, first.id, today)
    repository.create_list(active, "Workday", today)
    assert activation_set(active) == {(1, today), (2, today)}
    assert tracking_row(active, first.id, today) == 1
    assert tracking_row(active, second.id, today) == 0


def test_d6_unticked_again_counts_as_untouched(active, today):
    task = repository.add_task(active, "Buy milk", today)
    repository.toggle_task(active, task.id, today)
    repository.toggle_task(active, task.id, today)
    repository.create_list(active, "Workday", today)
    assert activation_set(active) == {(2, today)}
    assert tracking_row(active, task.id, today) is None


def test_d6_shared_task_in_other_activated_list_keeps_row(active, today):
    repository.create_list(active, "Workday", today)
    work = repository.add_task(active, "Ship it", today)
    shared = repository.add_task(active, "Read mail", today)
    repository.toggle_task(active, work.id, today)
    repository.switch_list(active, 1, today)
    own = repository.add_task(active, "Buy milk", today)
    linked, was_linked = repository.add_or_link_task(active, "read mail", today)
    assert was_linked is True
    assert linked.id == shared.id
    repository.switch_list(active, 2, today)
    assert activation_set(active) == {(2, today)}
    assert tracking_row(active, own.id, today) is None
    assert tracking_row(active, shared.id, today) == 0
    assert tracking_row(active, work.id, today) == 1


def test_d6_shared_task_in_unactivated_list_loses_row(active, today):
    shared = repository.add_task(active, "Read mail", today)
    other = active.execute("INSERT INTO lists (name) VALUES ('Archive')").lastrowid
    active.execute(
        "INSERT INTO task_lists (task_id, list_id) VALUES (?, ?)", (shared.id, other)
    )
    repository.create_list(active, "Workday", today)
    assert tracking_row(active, shared.id, today) is None
    assert activation_set(active) == {(3, today)}


def test_d6_only_touches_today(active, today, tomorrow):
    task = repository.add_task(active, "Buy milk", today)
    repository.toggle_task(active, task.id, today)
    repository.ensure_active_list_activated(active, tomorrow)
    repository.create_list(active, "Workday", tomorrow)
    assert activation_set(active) == {(1, today), (2, tomorrow)}
    assert tracking_row(active, task.id, today) == 1
    assert tracking_row(active, task.id, tomorrow) is None


def test_delete_list_deletes_only_its_own_tasks(active, today, tomorrow):
    shared = repository.add_task(active, "Read mail", today)
    repository.create_list(active, "Workday", today)
    own = repository.add_task(active, "Ship it", today)
    repository.add_task(active, "Review", today)
    repository.add_task(active, "read mail", today)
    repository.toggle_task(active, own.id, today)
    repository.ensure_active_list_activated(active, tomorrow)
    repository.switch_list(active, 1, tomorrow)
    deleted, removed = repository.delete_list(active, 2, tomorrow)
    assert deleted == List(id=2, name="Workday", active=False)
    assert removed == 2
    assert [row[0] for row in active.execute("SELECT title FROM tasks")] == [
        "Read mail"
    ]
    assert links(active) == {(shared.id, 1)}
    assert all(row[0] == 1 for row in activations(active))
    assert (
        active.execute(
            "SELECT COUNT(*) FROM daily_tracking WHERE task_id != ?", (shared.id,)
        ).fetchone()[0]
        == 0
    )
    assert repository.list_tasks(active, tomorrow) == [
        Task(id=shared.id, title="Read mail", done=False, shared=False)
    ]


def test_delete_list_with_no_tasks_counts_zero(active, today):
    created = repository.create_list(active, "Empty", today)
    repository.switch_list(active, 1, today)
    assert repository.delete_list(active, created.id, today) == (
        List(id=created.id, name="Empty", active=False),
        0,
    )


def test_delete_active_list_falls_back_to_inbox(active, today):
    inbox_task = repository.add_task(active, "Buy milk", today)
    created = repository.create_list(active, "Workday", today)
    repository.add_task(active, "Ship it", today)
    assert (1, today) not in activation_set(active)
    deleted, removed = repository.delete_list(active, created.id, today)
    assert deleted == List(id=created.id, name="Workday", active=True)
    assert removed == 1
    assert repository.get_active_list_id(active) == 1
    assert activation_set(active) == {(1, today)}
    assert tracking_row(active, inbox_task.id, today) == 0
    assert repository.list_lists(active) == [List(id=1, name="Inbox", active=True)]


def test_delete_unknown_list(active, today):
    with pytest.raises(ListNotFoundError) as exc:
        repository.delete_list(active, 7, today)
    assert str(exc.value) == "list 7 not found"


def test_delete_list_without_foreign_keys(active, today):
    created = repository.create_list(active, "Workday", today)
    task = repository.add_task(active, "Ship it", today)
    repository.switch_list(active, 1, today)
    active.execute("PRAGMA foreign_keys = OFF")
    assert repository.delete_list(active, created.id, today)[1] == 1
    assert count(active, "task_lists") == 0
    assert count(active, "tasks") == 0
    assert tracking_row(active, task.id, today) is None
    assert all(row[0] == 1 for row in activations(active))


def test_d8_add_links_existing_title(active, today):
    original = repository.add_task(active, "Buy milk", today)
    repository.create_list(active, "Workday", today)
    task, linked = repository.add_or_link_task(active, "  buy MILK ", today)
    assert linked is True
    assert task == Task(id=original.id, title="Buy milk", done=False, shared=True)
    assert count(active, "tasks") == 1
    assert links(active) == {(original.id, 1), (original.id, 2)}
    assert tracking_row(active, original.id, today) == 0
    assert repository.list_tasks(active, today) == [task]


def test_d8_new_title_is_not_linked(active, today):
    task, linked = repository.add_or_link_task(active, "Buy milk", today)
    assert linked is False
    assert task == Task(id=1, title="Buy milk", done=False, shared=False)


def test_d8_add_task_returns_task_when_linking(active, today):
    repository.add_task(active, "Buy milk", today)
    repository.create_list(active, "Workday", today)
    task = repository.add_task(active, "buy milk", today)
    assert task == Task(id=1, title="Buy milk", done=False, shared=True)


def test_d8_one_shared_tick(active, today):
    task = repository.add_task(active, "Buy milk", today)
    repository.create_list(active, "Workday", today)
    repository.add_task(active, "Buy milk", today)
    repository.toggle_task(active, task.id, today)
    repository.switch_list(active, 1, today)
    assert repository.list_tasks(active, today) == [
        Task(id=task.id, title="Buy milk", done=True, shared=True)
    ]
    assert count(active, "daily_tracking") == 1


def test_d8_link_keeps_done_state(active, today):
    task = repository.add_task(active, "Buy milk", today)
    repository.toggle_task(active, task.id, today)
    repository.create_list(active, "Workday", today)
    linked, was_linked = repository.add_or_link_task(active, "Buy milk", today)
    assert was_linked is True
    assert linked.done is True
    assert tracking_row(active, task.id, today) == 1


def test_d8_link_into_unactivated_list_adds_no_row(conn, today):
    task = repository.add_task(conn, "Buy milk", today)
    other = conn.execute("INSERT INTO lists (name) VALUES ('Work')").lastrowid
    conn.execute(
        "UPDATE app_state SET value = ? WHERE key = 'active_list_id'", (str(other),)
    )
    _, linked = repository.add_or_link_task(conn, "Buy milk", today)
    assert linked is True
    assert tracking_row(conn, task.id, today) is None


def test_d8_already_in_active_list(active, today):
    repository.add_task(active, "Buy milk", today)
    repository.create_list(active, "Workday", today)
    repository.add_task(active, "Buy milk", today)
    with pytest.raises(AlreadyInListError) as exc:
        repository.add_or_link_task(active, "BUY milk", today)
    assert str(exc.value) == 'a task titled "BUY milk" is already in this list'
    assert count(active, "task_lists") == 2


def test_list_tasks_fills_shared(active, today):
    repository.add_task(active, "Buy milk", today)
    repository.add_task(active, "Call mom", today)
    repository.create_list(active, "Workday", today)
    repository.add_task(active, "Buy milk", today)
    repository.switch_list(active, 1, today)
    assert [(t.title, t.shared) for t in repository.list_tasks(active, today)] == [
        ("Buy milk", True),
        ("Call mom", False),
    ]


def test_update_to_title_used_in_other_list_refused(active, today):
    repository.add_task(active, "Buy milk", today)
    repository.create_list(active, "Workday", today)
    task = repository.add_task(active, "Ship it", today)
    with pytest.raises(DuplicateTitleError):
        repository.update_task(active, task.id, "buy milk", today)


def test_d9_remove_shared_task_unlinks(active, today):
    task = repository.add_task(active, "Buy milk", today)
    repository.create_list(active, "Workday", today)
    repository.add_task(active, "Buy milk", today)
    repository.toggle_task(active, task.id, today)
    removed, deleted = repository.remove_task(active, task.id, today)
    assert deleted is False
    assert removed == Task(id=task.id, title="Buy milk", done=True, shared=False)
    assert links(active) == {(task.id, 1)}
    assert tracking_row(active, task.id, today) == 1
    assert repository.list_tasks(active, today) == []
    repository.switch_list(active, 1, today)
    assert repository.list_tasks(active, today) == [
        Task(id=task.id, title="Buy milk", done=True, shared=False)
    ]


def test_d9_remove_last_link_deletes_with_history(active, today, tomorrow):
    task = repository.add_task(active, "Buy milk", today)
    keep = repository.add_task(active, "Call mom", today)
    repository.toggle_task(active, task.id, today)
    repository.ensure_active_list_activated(active, tomorrow)
    removed, deleted = repository.remove_task(active, task.id, tomorrow)
    assert deleted is True
    assert removed == Task(id=task.id, title="Buy milk", done=False, shared=False)
    assert active.execute("SELECT id FROM tasks").fetchall()[0][0] == keep.id
    assert count(active, "tasks") == 1
    assert tracking_row(active, task.id, today) is None
    assert tracking_row(active, task.id, tomorrow) is None


def test_d9_remove_without_foreign_keys(active, today):
    task = repository.add_task(active, "Buy milk", today)
    active.execute("PRAGMA foreign_keys = OFF")
    assert repository.remove_task(active, task.id, today)[1] is True
    assert count(active, "tasks") == 0
    assert count(active, "daily_tracking") == 0


def test_d9_remove_task_not_in_active_list(active, today):
    repository.create_list(active, "Workday", today)
    task = repository.add_task(active, "Ship it", today)
    repository.switch_list(active, 1, today)
    with pytest.raises(TaskNotInListError) as exc:
        repository.remove_task(active, task.id, today)
    assert str(exc.value) == f'task {task.id} is not in list "Inbox"'
    assert count(active, "tasks") == 1


def test_d9_remove_unknown_task(active, today):
    with pytest.raises(TaskNotFoundError) as exc:
        repository.remove_task(active, 5, today)
    assert str(exc.value) == "task 5 not found"


def test_delete_task_removes_from_every_list(active, today):
    task = repository.add_task(active, "Buy milk", today)
    repository.create_list(active, "Workday", today)
    repository.add_task(active, "Buy milk", today)
    repository.delete_task(active, task.id)
    assert count(active, "task_lists") == 0
    repository.switch_list(active, 1, today)
    assert repository.list_tasks(active, today) == []


def test_new_errors_are_todo_errors():
    for error in (
        InvalidListNameError,
        DuplicateListNameError,
        ListNotFoundError,
        ProtectedListError,
        TaskNotInListError,
        AlreadyInListError,
    ):
        assert issubclass(error, repository.TodoError)


def ticked_in(conn, task_id, date):
    row = conn.execute(
        "SELECT ticked_in FROM daily_tracking WHERE task_id = ? AND date = ?",
        (task_id, date),
    ).fetchone()
    return None if row is None else row[0]


def shared_task(conn, today):
    task = repository.add_task(conn, "Read mail", today)
    repository.create_list(conn, "Workday", today)
    repository.add_task(conn, "Read mail", today)
    return task


def test_d16_tick_sets_and_untick_clears_ticked_in(active, today):
    task = repository.add_task(active, "Buy milk", today)
    assert ticked_in(active, task.id, today) is None
    repository.toggle_task(active, task.id, today)
    assert ticked_in(active, task.id, today) == 1
    repository.toggle_task(active, task.id, today)
    assert ticked_in(active, task.id, today) is None
    assert tracking_row(active, task.id, today) == 0


def test_d16_own_tick_keeps_list_tracked(active, today):
    task = repository.add_task(active, "Buy milk", today)
    repository.toggle_task(active, task.id, today)
    repository.create_list(active, "Workday", today)
    assert activation_set(active) == {(1, today), (2, today)}
    assert ticked_in(active, task.id, today) == 1


def test_d16_case1_other_list_never_opened(active, today):
    task = repository.add_task(active, "Read mail", today)
    other = repository.create_list(active, "Workday", today)
    repository.add_task(active, "Read mail", today)
    repository.switch_list(active, 1, today)
    assert activation_set(active) == {(1, today)}
    repository.toggle_task(active, task.id, today)
    assert ticked_in(active, task.id, today) == 1
    assert (other.id, today) not in activation_set(active)
    assert activation_set(active) == {(1, today)}


def test_d16_case2_ticked_before_opening_b(active, today):
    task = shared_task(active, today)
    repository.switch_list(active, 1, today)
    repository.toggle_task(active, task.id, today)
    repository.switch_list(active, 2, today)
    assert activation_set(active) == {(1, today), (2, today)}
    repository.switch_list(active, 1, today)
    assert activation_set(active) == {(1, today)}
    assert tracking_row(active, task.id, today) == 1
    assert ticked_in(active, task.id, today) == 1


def test_d16_case2_ticked_after_b_was_left(active, today):
    task = shared_task(active, today)
    repository.switch_list(active, 1, today)
    assert activation_set(active) == {(1, today)}
    repository.toggle_task(active, task.id, today)
    repository.switch_list(active, 2, today)
    repository.switch_list(active, 1, today)
    assert activation_set(active) == {(1, today)}
    assert tracking_row(active, task.id, today) == 1


def test_d16_case2_b_own_untouched_rows_removed(active, today):
    task = shared_task(active, today)
    own = repository.add_task(active, "Ship it", today)
    repository.switch_list(active, 1, today)
    repository.toggle_task(active, task.id, today)
    repository.switch_list(active, 2, today)
    assert tracking_row(active, own.id, today) == 0
    repository.switch_list(active, 1, today)
    assert tracking_row(active, own.id, today) is None
    assert tracking_row(active, task.id, today) == 1


def test_d16_case2b_tick_in_b_keeps_b_tracked(active, today):
    task = shared_task(active, today)
    repository.toggle_task(active, task.id, today)
    assert ticked_in(active, task.id, today) == 2
    repository.switch_list(active, 1, today)
    assert activation_set(active) == {(1, today), (2, today)}
    repository.create_list(active, "Home", today)
    assert activation_set(active) == {(2, today), (3, today)}
    assert tracking_row(active, task.id, today) == 1


def test_d16_untick_from_b_clears_credit_of_a(active, today):
    task = shared_task(active, today)
    repository.switch_list(active, 1, today)
    repository.toggle_task(active, task.id, today)
    repository.switch_list(active, 2, today)
    repository.toggle_task(active, task.id, today)
    assert tracking_row(active, task.id, today) == 0
    assert ticked_in(active, task.id, today) is None
    repository.switch_list(active, 1, today)
    assert activation_set(active) == {(1, today)}
    assert tracking_row(active, task.id, today) == 0
    repository.switch_list(active, 2, today)
    assert activation_set(active) == {(2, today)}


def test_d16_retick_from_b_credits_b(active, today):
    task = shared_task(active, today)
    repository.switch_list(active, 1, today)
    repository.toggle_task(active, task.id, today)
    repository.switch_list(active, 2, today)
    repository.toggle_task(active, task.id, today)
    repository.toggle_task(active, task.id, today)
    assert ticked_in(active, task.id, today) == 2
    repository.switch_list(active, 1, today)
    assert activation_set(active) == {(1, today), (2, today)}
    repository.switch_list(active, 2, today)
    assert activation_set(active) == {(2, today)}


def test_d16_removed_task_no_longer_touches_list(active, today):
    task = shared_task(active, today)
    repository.switch_list(active, 1, today)
    repository.toggle_task(active, task.id, today)
    _removed, deleted = repository.remove_task(active, task.id, today)
    assert deleted is False
    repository.switch_list(active, 2, today)
    assert activation_set(active) == {(2, today)}
    assert tracking_row(active, task.id, today) == 1


def test_d16_done_row_survives_cleanup_of_untouched_list(active, today):
    task = shared_task(active, today)
    repository.switch_list(active, 1, today)
    repository.toggle_task(active, task.id, today)
    repository.remove_task(active, task.id, today)
    repository.switch_list(active, 2, today)
    assert repository.list_tasks(active, today) == [
        Task(id=task.id, title="Read mail", done=True, shared=False)
    ]
    repository.switch_list(active, 1, today)
    assert activation_set(active) == {(1, today)}
    assert tracking_row(active, task.id, today) == 1
    assert ticked_in(active, task.id, today) == 1


def test_d16_cleanup_still_removes_not_done_rows(active, today):
    task = shared_task(active, today)
    repository.switch_list(active, 1, today)
    repository.remove_task(active, task.id, today)
    repository.switch_list(active, 2, today)
    assert tracking_row(active, task.id, today) == 0
    repository.switch_list(active, 1, today)
    assert tracking_row(active, task.id, today) is None


def test_d16_toggle_outside_active_list_credits_activated_list(active, today):
    task = repository.add_task(active, "Read mail", today)
    repository.toggle_task(active, task.id, today)
    repository.create_list(active, "Workday", today)
    repository.toggle_task(active, task.id, today)
    repository.toggle_task(active, task.id, today)
    assert ticked_in(active, task.id, today) == 1
    repository.create_list(active, "Home", today)
    assert activation_set(active) == {(1, today), (3, today)}


def test_d16_toggle_outside_active_list_picks_smallest_activated(active, today):
    task = repository.add_task(active, "Read mail", today)
    repository.toggle_task(active, task.id, today)
    repository.create_list(active, "Workday", today)
    repository.add_task(active, "Read mail", today)
    repository.toggle_task(active, task.id, today)
    repository.toggle_task(active, task.id, today)
    assert ticked_in(active, task.id, today) == 2
    repository.toggle_task(active, task.id, today)
    work = repository.add_task(active, "Ship it", today)
    repository.toggle_task(active, work.id, today)
    repository.create_list(active, "Home", today)
    assert activation_set(active) == {(1, today), (2, today), (3, today)}
    repository.toggle_task(active, task.id, today)
    assert ticked_in(active, task.id, today) == 1


def test_d16_toggle_with_no_activated_list_credits_none(active, today):
    task = shared_task(active, today)
    repository.remove_task(active, task.id, today)
    assert activation_set(active) == {(2, today)}
    assert links(active) == {(task.id, 1)}
    repository.toggle_task(active, task.id, today)
    assert tracking_row(active, task.id, today) == 1
    assert ticked_in(active, task.id, today) is None


@pytest.mark.parametrize("foreign_keys", ["ON", "OFF"])
def test_d16_deleting_credited_list_clears_ticked_in(active, today, foreign_keys):
    task = shared_task(active, today)
    repository.toggle_task(active, task.id, today)
    repository.switch_list(active, 1, today)
    active.execute(f"PRAGMA foreign_keys = {foreign_keys}")
    assert repository.delete_list(active, 2, today)[1] == 0
    assert tracking_row(active, task.id, today) == 1
    assert ticked_in(active, task.id, today) is None
