import json
import shutil
import subprocess

import pytest
from test_eww_design import YUCK, head, jq_programs, parse

from todo_app import cli, repository

D1 = "2026-12-02"
D2 = "2026-12-03"
D3 = "2026-12-04"
D4 = "2026-12-05"
D5 = "2026-12-06"
D6 = "2026-12-07"
TODAY = "2026-12-08"
OUTSIDE = "2026-12-01"


@pytest.fixture(scope="module")
def ring():
    binary = shutil.which("jq")
    if not binary:
        pytest.skip("jq not installed")
    forms = parse(YUCK.read_text(encoding="utf-8"))
    widgets = {form[1][1]: form for form in forms if head(form) == "defwidget"}
    programs = jq_programs(widgets)

    def run(name, data):
        _, program, raw = programs[name]
        out = subprocess.run(
            [binary, "-c", *(["-r"] if raw else []), program],
            input=json.dumps(data),
            capture_output=True,
            text=True,
            check=True,
        ).stdout.rstrip("\n")
        return out if raw else json.loads(out)

    def render(state):
        today = run("today", state["tasks"])
        return {
            "today": today["value"],
            "label": today["ratio"],
            "next": today["next"],
            "week": run("week", state["stats"]),
            "meta": run("meta", state["stats"]),
        }

    return render


def open_day(conn, day):
    repository.ensure_active_list_activated(conn, day)


def state(conn, day):
    open_day(conn, day)
    return json.loads(cli.state_line(conn, day))


def add(conn, day, *titles):
    open_day(conn, day)
    return [repository.add_task(conn, title, day).id for title in titles]


def tick(conn, day, *ids):
    open_day(conn, day)
    for task_id in ids:
        repository.toggle_task(conn, task_id, day)


def week(conn, day):
    return state(conn, day)["stats"]["week"]


def test_fresh_tasks_all_done_today_fill_both_rings(conn, ring):
    ids = add(conn, TODAY, "Read", "Run", "Cook")
    tick(conn, TODAY, *ids)
    shown = ring(state(conn, TODAY))
    assert shown["today"] == 100
    assert shown["label"] == "3/3"
    assert shown["week"] == 100
    assert shown["meta"] == "Week 100% · streak 1 days"
    assert shown["next"] == "All done today"


def test_reproduces_live_84_percent(conn, ring):
    early = add(conn, D5, "test1", "rewwrasrdtfyjhgfd")
    open_day(conn, D5)
    mid = add(conn, D6, "ewrhtyjuk")
    tick(conn, D6, *early, *mid)
    late = add(
        conn, TODAY, "fsgfhkjl;", "aegsrthyjuk", "erdhtjyukk", "sgfdhjkl", "asdfghj"
    )
    tick(conn, TODAY, *early, *mid, *late)
    result = week(conn, TODAY)
    assert (result["done"], result["tracked"], result["rate"]) == (11, 13, 84)
    assert result["active_days"] == 2
    shown = ring(state(conn, TODAY))
    assert shown["today"] == 100
    assert shown["label"] == "8/8"
    assert shown["week"] == 84
    assert shown["meta"] == "Week 84% · streak 2 days"


def test_misses_earlier_in_week_keep_week_below_full(conn, ring):
    ids = add(conn, D4, "Read", "Run")
    tick(conn, D4, ids[0])
    for day in (D5, D6, TODAY):
        tick(conn, day, *ids)
    shown = ring(state(conn, TODAY))
    assert shown["today"] == 100
    assert week(conn, TODAY)["done"] == 7
    assert week(conn, TODAY)["tracked"] == 8
    assert shown["week"] == 87


def test_a_whole_clean_week_reads_100(conn, ring):
    ids = add(conn, D1, "Read", "Run")
    for day in (D1, D2, D3, D4, D5, D6, TODAY):
        tick(conn, day, *ids)
    assert week(conn, TODAY)["tracked"] == 14
    assert ring(state(conn, TODAY))["week"] == 100


def test_days_the_widget_never_opened_do_not_count(conn, ring):
    ids = add(conn, D1, "Read")
    tick(conn, D1, *ids)
    tick(conn, TODAY, *ids)
    result = week(conn, TODAY)
    assert (result["done"], result["tracked"], result["days"]) == (2, 2, 7)
    assert ring(state(conn, TODAY))["week"] == 100


def test_window_is_rolling_seven_days(conn, ring):
    ids = add(conn, OUTSIDE, "Read")
    open_day(conn, OUTSIDE)
    tick(conn, TODAY, *ids)
    assert week(conn, TODAY)["tracked"] == 1
    assert ring(state(conn, TODAY))["week"] == 100
    assert week(conn, D6)["rate"] == 0


def test_miss_six_days_ago_still_counts(conn, ring):
    ids = add(conn, D1, "Read")
    tick(conn, TODAY, *ids)
    assert ring(state(conn, TODAY))["week"] == 50


def test_rate_rounds_down_so_near_full_is_99(conn, ring):
    ids = add(conn, D1, *[f"t{i}" for i in range(100)])
    open_day(conn, D1)
    tick(conn, TODAY, *ids)
    tick(conn, D1, *ids[:99])
    result = week(conn, TODAY)
    assert (result["done"], result["tracked"]) == (199, 200)
    assert ring(state(conn, TODAY))["week"] == 99


def test_week_counts_every_list_opened_today(conn, ring):
    inbox = add(conn, TODAY, "Read")
    work = repository.create_list(conn, "Work", TODAY)
    chores = add(conn, TODAY, "Email")
    tick(conn, TODAY, *chores)
    repository.switch_list(conn, 1, TODAY)
    tick(conn, TODAY, *inbox)
    shown = ring(state(conn, TODAY))
    assert shown["today"] == 100
    assert shown["week"] == 100
    repository.switch_list(conn, work.id, TODAY)
    assert ring(state(conn, TODAY))["label"] == "1/1"


def test_unfinished_list_from_today_pulls_week_down(conn, ring):
    work = repository.create_list(conn, "Work", TODAY)
    work_ids = add(conn, TODAY, "Email", "Report")
    tick(conn, TODAY, work_ids[0])
    repository.switch_list(conn, 1, TODAY)
    inbox = add(conn, TODAY, "Read")
    tick(conn, TODAY, *inbox)
    shown = ring(state(conn, TODAY))
    assert shown["today"] == 100
    assert shown["week"] == 66
    repository.switch_list(conn, work.id, TODAY)
    tick(conn, TODAY, work_ids[1])
    assert ring(state(conn, TODAY))["week"] == 100


def test_list_opened_but_untouched_is_forgotten(conn, ring):
    inbox = add(conn, TODAY, "Read")
    work = repository.create_list(conn, "Work", TODAY)
    add(conn, TODAY, "Email")
    repository.switch_list(conn, 1, TODAY)
    tick(conn, TODAY, *inbox)
    assert week(conn, TODAY)["tracked"] == 1
    assert ring(state(conn, TODAY))["week"] == 100
    assert work.id != 1


def test_shared_task_counts_once_per_day(conn, ring):
    inbox = add(conn, TODAY, "Read")
    repository.create_list(conn, "Work", TODAY)
    linked = add(conn, TODAY, "Read")
    assert linked == inbox
    tick(conn, TODAY, *inbox)
    result = week(conn, TODAY)
    assert (result["done"], result["tracked"]) == (1, 1)
    assert ring(state(conn, TODAY))["week"] == 100


def test_adding_a_task_after_finishing_drops_both_rings(conn, ring):
    ids = add(conn, TODAY, "Read")
    tick(conn, TODAY, *ids)
    assert ring(state(conn, TODAY))["week"] == 100
    add(conn, TODAY, "Run")
    shown = ring(state(conn, TODAY))
    assert shown["today"] == 50
    assert shown["week"] == 50
    assert shown["next"] == "Run"


def test_unticking_today_lowers_both_rings(conn, ring):
    ids = add(conn, TODAY, "Read", "Run")
    tick(conn, TODAY, *ids)
    tick(conn, TODAY, ids[1])
    shown = ring(state(conn, TODAY))
    assert shown["today"] == 50
    assert shown["week"] == 50
    assert shown["label"] == "1/2"


def test_deleting_a_missed_task_erases_its_misses(conn, ring):
    keep, drop = add(conn, D5, "Read", "Old")
    open_day(conn, D5)
    tick(conn, TODAY, keep)
    assert ring(state(conn, TODAY))["week"] == 25
    repository.remove_task(conn, drop, TODAY)
    assert week(conn, TODAY)["tracked"] == 2
    assert ring(state(conn, TODAY))["week"] == 50


def test_empty_day_shows_zero_rings(conn, ring):
    shown = ring(state(conn, TODAY))
    assert shown["today"] == 0
    assert shown["label"] == "0/0"
    assert shown["week"] == 0
    assert shown["meta"] == "Week — · streak 0 days"
    assert shown["next"] == "No tasks."


def test_today_ring_uses_only_active_list(conn, ring):
    inbox = add(conn, TODAY, "Read", "Run")
    tick(conn, TODAY, inbox[0])
    repository.create_list(conn, "Work", TODAY)
    work = add(conn, TODAY, "Email")
    tick(conn, TODAY, *work)
    shown = ring(state(conn, TODAY))
    assert shown["today"] == 100
    assert shown["label"] == "1/1"
    assert shown["week"] == 66


def test_week_ring_value_stays_within_0_to_100(conn, ring):
    ids = add(conn, D1, "Read", "Run", "Cook")
    for day, done in ((D1, ids[:1]), (D3, ids), (D6, ids[:2]), (TODAY, ids)):
        open_day(conn, day)
        tick(conn, day, *done)
    value = ring(state(conn, TODAY))["week"]
    assert 0 <= value <= 100
    result = week(conn, TODAY)
    assert value == result["done"] * 100 // result["tracked"]
