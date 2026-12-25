import sqlite3

import pytest

from todo_app import cli, db, repository, stats

KEYS = [
    "label",
    "from",
    "to",
    "done",
    "tracked",
    "rate",
    "active_days",
    "days",
    "tasks",
]


def add_task(conn, title, *lists):
    task_id = conn.execute("INSERT INTO tasks (title) VALUES (?)", (title,)).lastrowid
    for list_id in lists or (1,):
        conn.execute(
            "INSERT INTO task_lists (task_id, list_id) VALUES (?, ?)",
            (task_id, list_id),
        )
    return task_id


def track(conn, task_id, day, done):
    conn.execute(
        "INSERT INTO daily_tracking (task_id, date, is_done) VALUES (?, ?, ?)",
        (task_id, day, int(done)),
    )


def tick_days(conn, task_id, *days):
    for day in days:
        track(conn, task_id, day, True)


def test_streaks_empty(conn):
    assert stats.streaks(conn, "2026-01-15") == {"current": 0, "best": 0}


def test_streak_runs_to_today(conn):
    task = add_task(conn, "Read")
    tick_days(conn, task, "2026-01-13", "2026-01-14", "2026-01-15")
    assert stats.streaks(conn, "2026-01-15") == {"current": 3, "best": 3}


def test_streak_gap_day_breaks_run(conn):
    task = add_task(conn, "Read")
    tick_days(
        conn, task, "2026-01-10", "2026-01-11", "2026-01-12", "2026-01-14", "2026-01-15"
    )
    assert stats.streaks(conn, "2026-01-15") == {"current": 2, "best": 3}


def test_streak_day_with_rows_but_no_tick_breaks_run(conn):
    task = add_task(conn, "Read")
    tick_days(conn, task, "2026-01-12", "2026-01-13")
    track(conn, task, "2026-01-14", False)
    tick_days(conn, task, "2026-01-15")
    assert stats.streaks(conn, "2026-01-15") == {"current": 1, "best": 2}


def test_streak_today_without_tick_keeps_yesterday(conn):
    task = add_task(conn, "Read")
    tick_days(conn, task, "2026-01-12", "2026-01-13", "2026-01-14")
    track(conn, task, "2026-01-15", False)
    assert stats.streaks(conn, "2026-01-15") == {"current": 3, "best": 3}


def test_streak_without_today_row_keeps_yesterday(conn):
    task = add_task(conn, "Read")
    tick_days(conn, task, "2026-01-13", "2026-01-14")
    assert stats.streaks(conn, "2026-01-15") == {"current": 2, "best": 2}


def test_streak_breaks_after_full_missed_day(conn):
    task = add_task(conn, "Read")
    tick_days(conn, task, "2026-01-12", "2026-01-13")
    assert stats.streaks(conn, "2026-01-15") == {"current": 0, "best": 2}


def test_streak_best_across_all_history(conn):
    first = add_task(conn, "Read")
    second = add_task(conn, "Walk")
    tick_days(conn, first, "2025-11-28", "2025-11-29", "2025-11-30")
    tick_days(conn, second, "2025-12-01", "2025-12-02")
    tick_days(conn, first, "2026-01-14", "2026-01-15")
    assert stats.streaks(conn, "2026-01-15") == {"current": 2, "best": 5}


def test_streak_counts_any_task_tick_once_per_day(conn):
    first = add_task(conn, "Read")
    second = add_task(conn, "Walk")
    tick_days(conn, first, "2026-01-14")
    tick_days(conn, second, "2026-01-14", "2026-01-15")
    track(conn, first, "2026-01-15", False)
    assert stats.streaks(conn, "2026-01-15") == {"current": 2, "best": 2}


def test_streak_ignores_dates_after_today(conn):
    task = add_task(conn, "Read")
    tick_days(conn, task, "2026-01-15", "2026-01-16", "2026-01-17")
    assert stats.streaks(conn, "2026-01-15") == {"current": 1, "best": 1}


def test_range_keys_and_counts(conn):
    first = add_task(conn, "Read")
    second = add_task(conn, "Walk")
    tick_days(conn, first, "2026-01-09", "2026-01-10", "2026-01-15")
    track(conn, second, "2026-01-10", False)
    track(conn, second, "2026-01-15", False)
    track(conn, first, "2026-01-08", True)
    result = stats.range_stats(conn, "2026-01-09", "2026-01-15", "2026-01-15")
    assert list(result) == KEYS
    assert result == {
        "label": "Last 7 days",
        "from": "2026-01-09",
        "to": "2026-01-15",
        "done": 3,
        "tracked": 5,
        "rate": 60,
        "active_days": 3,
        "days": 7,
        "tasks": [
            {"id": first, "title": "Read", "done": 3, "tracked": 3, "rate": 100},
            {"id": second, "title": "Walk", "done": 0, "tracked": 2, "rate": 0},
        ],
    }


def test_range_task_keys(conn):
    task = add_task(conn, "Read")
    tick_days(conn, task, "2026-01-15")
    result = stats.range_stats(conn, "2026-01-15", "2026-01-15", "2026-01-15")
    assert [list(t) for t in result["tasks"]] == [
        ["id", "title", "done", "tracked", "rate"]
    ]


def test_range_empty(conn):
    result = stats.range_stats(conn, "2026-01-09", "2026-01-15", "2026-01-15")
    assert result["done"] == 0
    assert result["tracked"] == 0
    assert result["rate"] is None
    assert result["active_days"] == 0
    assert result["tasks"] == []


def test_range_custom_label(conn):
    result = stats.range_stats(conn, "2026-01-02", "2026-01-04", "2026-01-15")
    assert result["label"] == "2026-01-02 to 2026-01-04"
    assert result["days"] == 3


@pytest.mark.parametrize(
    ("done", "tracked", "rate"),
    [(2, 3, 66), (1, 3, 33), (1, 6, 16), (199, 200, 99), (3, 3, 100), (0, 4, 0)],
)
def test_rate_rounds_down(conn, done, tracked, rate):
    for i in range(tracked):
        task = add_task(conn, f"Task {i}")
        track(conn, task, "2026-01-15", i < done)
    result = stats.range_stats(conn, "2026-01-15", "2026-01-15", "2026-01-15")
    assert (result["done"], result["tracked"], result["rate"]) == (done, tracked, rate)


def test_rate_null_serializes(conn):
    result = stats.range_stats(conn, "2026-01-15", "2026-01-15", "2026-01-15")
    assert '"rate":null' in cli.to_json(result)


def test_tasks_order_rate_desc_then_title(conn):
    ids = {}
    for title, ticks in [
        ("zeta", 2),
        ("Alpha", 1),
        ("beta", 1),
        ("Gamma", 0),
        ("delta", 2),
    ]:
        ids[title] = add_task(conn, title)
        for i, day in enumerate(["2026-01-14", "2026-01-15"]):
            track(conn, ids[title], day, i < ticks)
    result = stats.range_stats(conn, "2026-01-09", "2026-01-15", "2026-01-15")
    assert [(t["title"], t["rate"]) for t in result["tasks"]] == [
        ("delta", 100),
        ("zeta", 100),
        ("Alpha", 50),
        ("beta", 50),
        ("Gamma", 0),
    ]


def test_tasks_order_none_rate_last():
    items = [
        {"id": 1, "title": "a", "rate": None},
        {"id": 2, "title": "b", "rate": 0},
        {"id": 3, "title": "c", "rate": 10},
    ]
    assert [i["id"] for i in sorted(items, key=stats._task_key)] == [3, 2, 1]


def test_tasks_only_with_rows_in_range(conn):
    inside = add_task(conn, "Inside")
    outside = add_task(conn, "Outside")
    tick_days(conn, inside, "2026-01-15")
    tick_days(conn, outside, "2026-01-01")
    result = stats.range_stats(conn, "2026-01-09", "2026-01-15", "2026-01-15")
    assert [t["id"] for t in result["tasks"]] == [inside]


def test_task_removed_from_its_lists_still_appears(conn, today):
    with db.transaction(conn):
        repository.ensure_active_list_activated(conn, today)
        repository.add_or_link_task(conn, "Read", today)
        repository.toggle_task(conn, 1, today)
        repository.create_list(conn, "Work", today)
        repository.add_or_link_task(conn, "Read", today)
        repository.switch_list(conn, 1, today)
        repository.remove_task(conn, 1, today)
    assert repository.list_tasks(conn, today) == []
    result = stats.range_stats(conn, today, today, today)
    assert result["tasks"] == [
        {"id": 1, "title": "Read", "done": 1, "tracked": 1, "rate": 100}
    ]


def test_task_in_no_list_still_appears(conn):
    task = add_task(conn, "Old")
    tick_days(conn, task, "2026-01-15")
    conn.execute("DELETE FROM task_lists WHERE task_id = ?", (task,))
    result = stats.range_stats(conn, "2026-01-15", "2026-01-15", "2026-01-15")
    assert result["tasks"] == [
        {"id": task, "title": "Old", "done": 1, "tracked": 1, "rate": 100}
    ]


def test_deleted_task_has_no_history(conn):
    task = add_task(conn, "Gone")
    tick_days(conn, task, "2026-01-15")
    with db.transaction(conn):
        repository.delete_task(conn, task)
    result = stats.range_stats(conn, "2026-01-15", "2026-01-15", "2026-01-15")
    assert (result["done"], result["tracked"], result["tasks"]) == (0, 0, [])


def test_week_bounds_across_month_boundary(conn):
    task = add_task(conn, "Read")
    tick_days(conn, task, "2026-02-24", "2026-02-25", "2026-03-03")
    result = stats.week_stats(conn, "2026-03-03")
    assert (result["label"], result["from"], result["to"], result["days"]) == (
        "Last 7 days",
        "2026-02-25",
        "2026-03-03",
        7,
    )
    assert (result["done"], result["active_days"]) == (2, 2)


def test_week_bounds_across_year_boundary():
    assert stats.week_bounds("2026-01-03") == ("2025-12-28", "2026-01-03")


def test_month_bounds_mid_month(conn):
    task = add_task(conn, "Read")
    tick_days(conn, task, "2026-11-30", "2026-12-01", "2026-12-07")
    result = stats.month_stats(conn, "2026-12-07")
    assert (result["label"], result["from"], result["to"], result["days"]) == (
        "December 2026",
        "2026-12-01",
        "2026-12-07",
        7,
    )
    assert result["done"] == 2


def test_month_on_first_of_month(conn):
    task = add_task(conn, "Read")
    tick_days(conn, task, "2026-02-28", "2026-03-01")
    result = stats.month_stats(conn, "2026-03-01")
    assert (result["label"], result["from"], result["to"], result["days"]) == (
        "March 2026",
        "2026-03-01",
        "2026-03-01",
        1,
    )
    assert (result["done"], result["tracked"], result["active_days"]) == (1, 1, 1)


def test_month_days_last_day_of_month():
    assert stats.month_bounds("2028-02-29") == ("2028-02-01", "2028-02-29")


def test_month_on_seventh_keeps_month_label(conn):
    payload = stats.stats_payload(conn, "2026-12-07")
    assert payload["week"]["label"] == "Last 7 days"
    assert payload["month"]["label"] == "December 2026"
    assert payload["week"]["from"] == payload["month"]["from"] == "2026-12-01"


@pytest.mark.parametrize(
    ("today", "label"),
    [
        ("2026-01-15", "January 2026"),
        ("2026-06-30", "June 2026"),
        ("2027-12-31", "December 2027"),
    ],
)
def test_month_label_english(today, label):
    assert stats.month_label(today) == label


def test_stats_payload_shape(conn):
    task = add_task(conn, "Read")
    tick_days(conn, task, "2026-01-14", "2026-01-15")
    payload = stats.stats_payload(conn, "2026-01-15")
    assert list(payload) == ["streak", "week", "month"]
    assert payload["streak"] == {"current": 2, "best": 2}
    assert list(payload["week"]) == KEYS
    assert list(payload["month"]) == KEYS
    assert payload["month"]["days"] == 15


def test_stats_payload_is_read_only(conn):
    task = add_task(conn, "Read")
    tick_days(conn, task, "2026-01-15")
    before = conn.total_changes
    stats.stats_payload(conn, "2026-01-15")
    assert conn.total_changes == before


def test_stats_do_not_use_system_date(conn, monkeypatch):
    task = add_task(conn, "Read")
    tick_days(conn, task, "2020-05-04")

    class Broken:
        @staticmethod
        def today():
            raise AssertionError("date.today called")

        fromisoformat = staticmethod(stats.date.fromisoformat)

    monkeypatch.setattr(stats, "date", Broken)
    payload = stats.stats_payload(conn, "2020-05-04")
    assert payload["streak"] == {"current": 1, "best": 1}
    assert payload["month"]["label"] == "May 2020"


def test_stats_sql_error_propagates(conn):
    conn.execute("DROP TABLE daily_tracking")
    with pytest.raises(sqlite3.OperationalError):
        stats.stats_payload(conn, "2026-01-15")
