import os
import sqlite3
import subprocess
import sys
from contextlib import closing
from datetime import date

import pytest

from todo_app import cli


@pytest.fixture
def todo(db_file):
    env = {**os.environ, "STEADY_DB": str(db_file)}

    def run(*args):
        return subprocess.run(
            [sys.executable, "-m", "todo_app", *args],
            capture_output=True,
            check=False,
            text=True,
            env=env,
        )

    return run


def test_list_json_shape(todo):
    todo("add", "Buy milk")
    result = todo("list", "--json")
    assert result.returncode == 0
    assert (
        result.stdout == '[{"id":1,"title":"Buy milk","done":false,"shared":false}]\n'
    )
    assert result.stderr == ""


def test_list_json_done_true(todo):
    todo("add", "Buy milk")
    todo("toggle", "1")
    result = todo("list", "--json")
    assert result.stdout == '[{"id":1,"title":"Buy milk","done":true,"shared":false}]\n'


def test_list_json_empty(todo):
    result = todo("list", "--json")
    assert result.returncode == 0
    assert result.stdout == "[]\n"


def test_list_empty_plain(todo):
    result = todo("list")
    assert result.returncode == 0
    assert result.stdout == "No tasks.\n"


def test_list_plain_alignment(todo):
    todo("add", "Buy milk")
    todo("add", "Call mom")
    for i in range(3, 12):
        todo("add", f"Filler {i}")
        todo("delete", str(i))
    added = todo("add", "Water plants")
    assert added.stdout == "Added 12: Water plants\n"
    todo("toggle", "2")
    result = todo("list")
    assert result.returncode == 0
    assert result.stdout == (
        " 1  [ ] Buy milk\n 2  [x] Call mom\n12  [ ] Water plants\n"
    )


def test_confirmation_lines(todo):
    result = todo("add", "  Buy milk  ")
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "Added 1: Buy milk\n",
        "",
    )
    result = todo("update", "1", "Buy oat milk")
    assert (result.returncode, result.stdout) == (0, "Updated 1: Buy oat milk\n")
    result = todo("toggle", "1")
    assert (result.returncode, result.stdout) == (0, "Toggled 1: done\n")
    result = todo("toggle", "1")
    assert (result.returncode, result.stdout) == (0, "Toggled 1: not done\n")
    result = todo("delete", "1")
    assert (result.returncode, result.stdout) == (0, "Deleted 1\n")
    assert todo("list").stdout == "No tasks.\n"


@pytest.mark.parametrize(
    "args",
    [
        ("update", "7", "New title"),
        ("toggle", "7"),
        ("delete", "7"),
    ],
)
def test_not_found(todo, args):
    result = todo(*args)
    assert result.returncode == 1
    assert result.stdout == ""
    assert result.stderr == "steady: error: task 7 not found\n"


def test_duplicate_title(todo):
    todo("add", "Buy milk")
    result = todo("add", "buy MILK")
    assert result.returncode == 1
    assert (
        result.stderr
        == 'steady: error: a task titled "buy MILK" is already in this list\n'
    )


def test_edit_lock(todo):
    todo("add", "Buy milk")
    todo("toggle", "1")
    result = todo("update", "1", "Buy oat milk")
    assert result.returncode == 1
    assert result.stderr == "steady: error: task 1 is done; untick it before editing\n"


def test_empty_title(todo):
    result = todo("add", "   ")
    assert result.returncode == 1
    assert result.stderr == "steady: error: title cannot be empty\n"


def test_too_long_title(todo):
    result = todo("add", "x" * 201)
    assert result.returncode == 1
    assert result.stderr == "steady: error: title is longer than 200 characters\n"


def test_max_length_title_ok(todo):
    result = todo("add", "x" * 200)
    assert result.returncode == 0


def test_rejected_add_leaves_list_unchanged(todo):
    todo("add", "Buy milk")
    todo("add", "Buy milk")
    assert (
        todo("list", "--json").stdout
        == '[{"id":1,"title":"Buy milk","done":false,"shared":false}]\n'
    )


@pytest.mark.parametrize(
    "args",
    [
        (),
        ("toggle", "abc"),
        ("delete", "1.5"),
        ("update", "x", "Title"),
        ("frobnicate",),
        ("add",),
    ],
)
def test_usage_errors(todo, args):
    result = todo(*args)
    assert result.returncode == 2
    assert result.stdout == ""
    assert result.stderr.startswith("usage: steady")


def test_main_in_process_returns_int(db_file, capsys):
    assert cli.main(["add", "Buy milk"]) == 0
    assert cli.main(["list", "--json"]) == 0
    assert cli.main(["toggle", "99"]) == 1
    captured = capsys.readouterr()
    assert (
        captured.out
        == 'Added 1: Buy milk\n[{"id":1,"title":"Buy milk","done":false,"shared":false}]\n'
    )
    assert captured.err == "steady: error: task 99 not found\n"


def test_main_usage_error_raises_system_exit(db_file):
    with pytest.raises(SystemExit) as excinfo:
        cli.main([])
    assert excinfo.value.code == 2


def outcome(result):
    return (result.returncode, result.stdout, result.stderr)


def test_lists_plain(todo):
    result = todo("lists")
    assert outcome(result) == (0, "* 1  Inbox\n", "")


def test_lists_json_shape(todo):
    todo("lists", "new", "Café")
    result = todo("lists", "--json")
    assert outcome(result) == (
        0,
        '[{"id":1,"name":"Inbox","active":false},{"id":2,"name":"Café","active":true}]\n',
        "",
    )


def test_lists_plain_alignment(db_file, capsys):
    for i in range(2, 10):
        assert cli.main(["lists", "new", f"Temp {i}"]) == 0
        assert cli.main(["switch", "1"]) == 0
        assert cli.main(["lists", "delete", f"Temp {i}"]) == 0
    assert cli.main(["lists", "new", "Workday"]) == 0
    assert cli.main(["switch", "Inbox"]) == 0
    assert cli.main(["lists", "new", "Errands"]) == 0
    capsys.readouterr()
    assert cli.main(["lists"]) == 0
    assert capsys.readouterr().out == ("   1  Inbox\n  10  Workday\n* 11  Errands\n")


def test_lists_new(todo):
    assert outcome(todo("lists", "new", "  Workday ")) == (
        0,
        "Created list 2: Workday\n",
        "",
    )
    assert todo("lists").stdout == "  1  Inbox\n* 2  Workday\n"
    assert todo("list").stdout == "No tasks.\n"


def test_lists_rename(todo):
    todo("lists", "new", "Workday")
    assert outcome(todo("lists", "rename", "workday", "Office")) == (
        0,
        "Renamed list 2: Office\n",
        "",
    )
    assert outcome(todo("lists", "rename", "2", "OFFICE")) == (
        0,
        "Renamed list 2: OFFICE\n",
        "",
    )
    assert outcome(todo("lists", "rename", "1", "Home")) == (
        0,
        "Renamed list 1: Home\n",
        "",
    )


def test_lists_delete_counts(todo):
    todo("add", "Shared")
    todo("lists", "new", "Workday")
    todo("add", "A")
    todo("add", "B")
    todo("add", "C")
    todo("add", "shared")
    assert outcome(todo("lists", "delete", "Workday")) == (
        0,
        "Deleted list 2: Workday (3 tasks deleted)\n",
        "",
    )
    assert todo("lists").stdout == "* 1  Inbox\n"
    assert todo("list", "--json").stdout == (
        '[{"id":1,"title":"Shared","done":false,"shared":false}]\n'
    )
    todo("lists", "new", "One")
    todo("add", "Only")
    assert (
        todo("lists", "delete", "3").stdout == "Deleted list 3: One (1 task deleted)\n"
    )
    todo("lists", "new", "Empty")
    assert todo("lists", "delete", "Empty").stdout == (
        "Deleted list 4: Empty (0 tasks deleted)\n"
    )


def test_lists_delete_inbox_refused(todo):
    todo("lists", "rename", "Inbox", "Home")
    result = todo("lists", "delete", "1")
    assert outcome(result) == (
        1,
        "",
        'steady: error: list "Home" is the inbox and cannot be deleted\n',
    )


def test_switch(todo):
    todo("add", "Buy milk")
    todo("lists", "new", "Workday")
    assert outcome(todo("switch", "inbox")) == (0, "Switched to Inbox\n", "")
    assert outcome(todo("switch", "Inbox")) == (0, "Switched to Inbox\n", "")
    assert todo("list").stdout == "1  [ ] Buy milk\n"
    assert outcome(todo("switch", "2")) == (0, "Switched to Workday\n", "")
    assert todo("list").stdout == "No tasks.\n"


def test_switch_name_before_id(todo):
    todo("lists", "new", "Workday")
    todo("lists", "new", "2")
    todo("switch", "Inbox")
    assert todo("switch", "2").stdout == "Switched to 2\n"
    assert todo("lists").stdout == "  1  Inbox\n  2  Workday\n* 3  2\n"


def test_add_links_existing_title(todo):
    todo("add", "Buy milk")
    todo("lists", "new", "Workday")
    assert outcome(todo("add", "BUY MILK")) == (0, "Linked 1: Buy milk\n", "")
    assert todo("list", "--json").stdout == (
        '[{"id":1,"title":"Buy milk","done":false,"shared":true}]\n'
    )
    result = todo("add", "buy milk")
    assert outcome(result) == (
        1,
        "",
        'steady: error: a task titled "buy milk" is already in this list\n',
    )


def test_shared_tick_visible_in_both_lists(todo):
    todo("add", "Buy milk")
    todo("lists", "new", "Workday")
    todo("add", "Buy milk")
    todo("toggle", "1")
    todo("switch", "Inbox")
    assert todo("list", "--json").stdout == (
        '[{"id":1,"title":"Buy milk","done":true,"shared":true}]\n'
    )


def test_remove(todo):
    todo("add", "Buy milk")
    todo("lists", "new", "Workday")
    todo("add", "Buy milk")
    assert outcome(todo("remove", "1")) == (0, "Removed 1: Buy milk\n", "")
    assert todo("list").stdout == "No tasks.\n"
    todo("switch", "Inbox")
    assert outcome(todo("remove", "1")) == (0, "Deleted 1: Buy milk\n", "")
    todo("switch", "Workday")
    assert todo("add", "Buy milk").stdout == "Added 2: Buy milk\n"


def test_remove_not_in_active_list(todo):
    todo("lists", "new", "Workday")
    todo("add", "Ship it")
    todo("switch", "Inbox")
    result = todo("remove", "1")
    assert outcome(result) == (1, "", 'steady: error: task 1 is not in list "Inbox"\n')


def test_remove_unknown(todo):
    assert outcome(todo("remove", "9")) == (1, "", "steady: error: task 9 not found\n")


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (("switch", "Nope"), 'list "Nope" not found'),
        (("switch", "42"), "list 42 not found"),
        (("lists", "rename", "Nope", "X"), 'list "Nope" not found'),
        (("lists", "delete", "42"), "list 42 not found"),
        (("lists", "new", "   "), "list name cannot be empty"),
        (("lists", "new", "x" * 41), "list name is longer than 40 characters"),
        (("lists", "new", "INBOX"), 'a list named "INBOX" already exists'),
        (("lists", "rename", "1", ""), "list name cannot be empty"),
    ],
)
def test_list_errors(todo, args, message):
    assert outcome(todo(*args)) == (1, "", f"steady: error: {message}\n")
    assert todo("lists").stdout == "* 1  Inbox\n"


def test_list_name_max_length_ok(todo):
    assert todo("lists", "new", "x" * 40).returncode == 0


def test_dash_names_after_double_dash(todo):
    assert todo("lists", "new", "--", "-x").stdout == "Created list 2: -x\n"
    assert todo("lists", "rename", "2", "--", "--help").stdout == (
        "Renamed list 2: --help\n"
    )
    assert todo("switch", "--", "--HELP").stdout == "Switched to --help\n"
    assert todo("lists", "new", "--", "--json").stdout == "Created list 3: --json\n"
    assert todo("lists", "delete", "--", "--help").stdout == (
        "Deleted list 2: --help (0 tasks deleted)\n"
    )
    assert todo("add", "--", "-dash task").stdout == "Added 1: -dash task\n"


@pytest.mark.parametrize(
    "args",
    [
        ("switch",),
        ("remove",),
        ("remove", "abc"),
        ("lists", "frob"),
        ("lists", "new"),
        ("lists", "rename", "2"),
        ("lists", "delete"),
    ],
)
def test_lists_usage_errors(todo, args):
    result = todo(*args)
    assert result.returncode == 2
    assert result.stdout == ""
    assert result.stderr.startswith("usage: steady")


def test_d6_switch_cleans_untouched_list(todo, db_file):
    today = date.today().isoformat()
    todo("add", "Buy milk")
    todo("add", "Call mom")
    todo("lists", "new", "Workday")
    todo("add", "Ship it")
    todo("toggle", "3")
    todo("switch", "Inbox")
    with closing(sqlite3.connect(db_file)) as conn:
        activations = conn.execute(
            "SELECT list_id FROM list_activations WHERE date = ? ORDER BY list_id",
            (today,),
        ).fetchall()
        tracking = conn.execute(
            "SELECT task_id, is_done FROM daily_tracking WHERE date = ? ORDER BY task_id",
            (today,),
        ).fetchall()
    assert activations == [(1,), (2,)]
    assert tracking == [(1, 0), (2, 0), (3, 1)]
    todo("switch", "Workday")
    with closing(sqlite3.connect(db_file)) as conn:
        activations = conn.execute(
            "SELECT list_id FROM list_activations WHERE date = ?", (today,)
        ).fetchall()
        tracking = conn.execute(
            "SELECT task_id FROM daily_tracking WHERE date = ?", (today,)
        ).fetchall()
    assert activations == [(2,)]
    assert tracking == [(3,)]


def test_id_flag_skips_name_match(todo):
    todo("lists", "new", "Work")
    todo("lists", "new", "2")
    assert todo("switch", "--id", "2").stdout == "Switched to Work\n"
    assert todo("switch", "2").stdout == "Switched to 2\n"
    assert todo("lists", "rename", "--id", "2", "Office").stdout == (
        "Renamed list 2: Office\n"
    )
    result = todo("lists", "delete", "--id", "2")
    assert result.stdout == "Deleted list 2: Office (0 tasks deleted)\n"
    assert todo("lists").stdout == "  1  Inbox\n* 3  2\n"


def test_id_flag_rejects_non_numeric_reference(todo):
    todo("lists", "new", "Work")
    result = todo("switch", "--id", "Work")
    assert result.returncode == 1
    assert result.stderr == 'steady: error: list "Work" not found\n'


def test_d16_tick_in_other_list_does_not_track_opened_list(todo, db_file):
    today = date.today().isoformat()
    todo("add", "Buy milk")
    todo("lists", "new", "Workday")
    todo("add", "Buy milk")
    todo("switch", "Inbox")
    assert outcome(todo("toggle", "1"))[0] == 0
    todo("switch", "Workday")
    assert todo("list", "--json").stdout == (
        '[{"id":1,"title":"Buy milk","done":true,"shared":true}]\n'
    )
    todo("switch", "Inbox")
    with closing(sqlite3.connect(db_file)) as conn:
        activations = conn.execute(
            "SELECT list_id FROM list_activations WHERE date = ?", (today,)
        ).fetchall()
        tracking = conn.execute(
            "SELECT task_id, is_done, ticked_in FROM daily_tracking WHERE date = ?",
            (today,),
        ).fetchall()
    assert activations == [(1,)]
    assert tracking == [(1, 1, 1)]


def stats_day(monkeypatch, day):
    monkeypatch.setattr(cli, "today", lambda: day)


def stats_fixture(db_file, monkeypatch, capsys):
    stats_day(monkeypatch, "2026-12-05")
    assert cli.main(["add", "Read"]) == 0
    assert cli.main(["add", "Walk the dog"]) == 0
    assert cli.main(["toggle", "1"]) == 0
    stats_day(monkeypatch, "2026-12-06")
    assert cli.main(["toggle", "1"]) == 0
    assert cli.main(["toggle", "2"]) == 0
    stats_day(monkeypatch, "2026-12-07")
    assert cli.main(["toggle", "1"]) == 0
    capsys.readouterr()


def test_stats_defaults_to_week_plain(db_file, monkeypatch, capsys):
    stats_fixture(db_file, monkeypatch, capsys)
    assert cli.main(["stats"]) == 0
    default = capsys.readouterr()
    assert cli.main(["stats", "--range", "week"]) == 0
    assert capsys.readouterr().out == default.out
    assert default.err == ""
    assert default.out == (
        "Last 7 days (2026-12-01 to 2026-12-07)\n"
        "66%  4/6 done  3/7 active days\n"
        "streak 3 · best 3\n"
        "100%  3/3  Read\n"
        " 33%  1/3  Walk the dog\n"
    )


def test_stats_month_plain(db_file, monkeypatch, capsys):
    stats_fixture(db_file, monkeypatch, capsys)
    assert cli.main(["stats", "--range", "month"]) == 0
    assert capsys.readouterr().out == (
        "December 2026 (2026-12-01 to 2026-12-07)\n"
        "66%  4/6 done  3/7 active days\n"
        "streak 3 · best 3\n"
        "100%  3/3  Read\n"
        " 33%  1/3  Walk the dog\n"
    )


def test_stats_week_json(db_file, monkeypatch, capsys):
    stats_fixture(db_file, monkeypatch, capsys)
    assert cli.main(["stats", "--json"]) == 0
    default = capsys.readouterr().out
    assert cli.main(["stats", "--range", "week", "--json"]) == 0
    assert capsys.readouterr().out == default
    assert default == (
        '{"label":"Last 7 days","from":"2026-12-01","to":"2026-12-07",'
        '"done":4,"tracked":6,"rate":66,"active_days":3,"days":7,'
        '"tasks":[{"id":1,"title":"Read","done":3,"tracked":3,"rate":100},'
        '{"id":2,"title":"Walk the dog","done":1,"tracked":3,"rate":33}],'
        '"streak":{"current":3,"best":3}}\n'
    )


def test_stats_month_json(db_file, monkeypatch, capsys):
    stats_fixture(db_file, monkeypatch, capsys)
    stats_day(monkeypatch, "2027-01-01")
    assert cli.main(["stats", "--range", "month", "--json"]) == 0
    assert capsys.readouterr().out == (
        '{"label":"January 2027","from":"2027-01-01","to":"2027-01-01",'
        '"done":0,"tracked":2,"rate":0,"active_days":0,"days":1,'
        '"tasks":[{"id":1,"title":"Read","done":0,"tracked":1,"rate":0},'
        '{"id":2,"title":"Walk the dog","done":0,"tracked":1,"rate":0}],'
        '"streak":{"current":0,"best":3}}\n'
    )


def test_stats_empty(todo):
    result = todo("stats")
    lines = result.stdout.splitlines()
    assert result.returncode == 0
    assert result.stderr == ""
    assert lines[0].startswith("Last 7 days (")
    assert lines[1:] == [
        "—  0/0 done  0/7 active days",
        "streak 0 · best 0",
        "No data yet.",
    ]


def test_stats_empty_json_rate_null(todo):
    result = todo("stats", "--range", "month", "--json")
    assert result.returncode == 0
    assert '"rate":null' in result.stdout
    assert '"tasks":[],"streak":{"current":0,"best":0}}\n' in result.stdout


def test_stats_activates_today(todo, db_file):
    todo("add", "Read")
    with closing(sqlite3.connect(db_file)) as conn:
        conn.execute("DELETE FROM daily_tracking")
        conn.execute("DELETE FROM list_activations")
        conn.commit()
    result = todo("stats", "--json")
    assert '"tracked":1' in result.stdout
    with closing(sqlite3.connect(db_file)) as conn:
        assert conn.execute("SELECT COUNT(*) FROM list_activations").fetchone()[0] == 1


@pytest.mark.parametrize(
    "args",
    [("stats", "--range", "year"), ("stats", "extra"), ("stats", "--range")],
)
def test_stats_usage_errors(todo, args):
    result = todo(*args)
    assert result.returncode == 2
    assert result.stdout == ""
    assert result.stderr.startswith("usage: steady")


def test_list_and_lists_json_unchanged_by_stats(todo):
    todo("add", "Buy milk")
    todo("toggle", "1")
    assert todo("list", "--json").stdout == (
        '[{"id":1,"title":"Buy milk","done":true,"shared":false}]\n'
    )
    assert todo("lists", "--json").stdout == '[{"id":1,"name":"Inbox","active":true}]\n'
