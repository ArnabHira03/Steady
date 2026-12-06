import os
import subprocess
import sys

import pytest

from todo_app import cli


@pytest.fixture
def todo(db_file):
    env = {**os.environ, "EWW_TODO_DB": str(db_file)}

    def run(*args):
        return subprocess.run(
            [sys.executable, "-m", "todo_app", *args],
            capture_output=True,
            text=True,
            env=env,
        )

    return run


def test_list_json_shape(todo):
    todo("add", "Buy milk")
    result = todo("list", "--json")
    assert result.returncode == 0
    assert result.stdout == '[{"id":1,"title":"Buy milk","done":false}]\n'
    assert result.stderr == ""


def test_list_json_done_true(todo):
    todo("add", "Buy milk")
    todo("toggle", "1")
    result = todo("list", "--json")
    assert result.stdout == '[{"id":1,"title":"Buy milk","done":true}]\n'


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
        " 1  [ ] Buy milk\n"
        " 2  [x] Call mom\n"
        "12  [ ] Water plants\n"
    )


def test_confirmation_lines(todo):
    result = todo("add", "  Buy milk  ")
    assert (result.returncode, result.stdout, result.stderr) == (0, "Added 1: Buy milk\n", "")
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
    assert result.stderr == "todo: error: task 7 not found\n"


def test_duplicate_title(todo):
    todo("add", "Buy milk")
    result = todo("add", "buy MILK")
    assert result.returncode == 1
    assert result.stderr == 'todo: error: a task titled "buy MILK" already exists\n'


def test_edit_lock(todo):
    todo("add", "Buy milk")
    todo("toggle", "1")
    result = todo("update", "1", "Buy oat milk")
    assert result.returncode == 1
    assert result.stderr == "todo: error: task 1 is done; untick it before editing\n"


def test_empty_title(todo):
    result = todo("add", "   ")
    assert result.returncode == 1
    assert result.stderr == "todo: error: title cannot be empty\n"


def test_too_long_title(todo):
    result = todo("add", "x" * 201)
    assert result.returncode == 1
    assert result.stderr == "todo: error: title is longer than 200 characters\n"


def test_max_length_title_ok(todo):
    result = todo("add", "x" * 200)
    assert result.returncode == 0


def test_rejected_add_leaves_list_unchanged(todo):
    todo("add", "Buy milk")
    todo("add", "Buy milk")
    assert todo("list", "--json").stdout == '[{"id":1,"title":"Buy milk","done":false}]\n'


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
    assert result.stderr.startswith("usage: todo")


def test_main_in_process_returns_int(db_file, capsys):
    assert cli.main(["add", "Buy milk"]) == 0
    assert cli.main(["list", "--json"]) == 0
    assert cli.main(["toggle", "99"]) == 1
    captured = capsys.readouterr()
    assert captured.out == 'Added 1: Buy milk\n[{"id":1,"title":"Buy milk","done":false}]\n'
    assert captured.err == "todo: error: task 99 not found\n"


def test_main_usage_error_raises_system_exit(db_file):
    with pytest.raises(SystemExit) as excinfo:
        cli.main([])
    assert excinfo.value.code == 2
