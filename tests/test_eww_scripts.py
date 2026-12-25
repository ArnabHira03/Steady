import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

EWW_DIR = Path(__file__).resolve().parent.parent / "eww"
ACTION = EWW_DIR / "action.sh"
LAUNCH = EWW_DIR / "launch.sh"
INSTALL = EWW_DIR / "install-autostart.sh"
SCRIPTS = [ACTION, LAUNCH, INSTALL]

FAKE_EWW = r"""#!/usr/bin/env python3
import json
import os
import sys
from pathlib import Path

state = Path(os.environ["FAKE_EWW_STATE"])
with open(state / "log.jsonl", "a", encoding="utf-8") as log:
    log.write(json.dumps(sys.argv[1:], ensure_ascii=False) + "\n")
args = sys.argv[1:]
if args[:1] == ["--config"]:
    args = args[2:]
command = args[0] if args else ""
if command == "ping":
    sys.exit(0 if (state / "running").exists() else 1)
if command == "daemon":
    if os.environ.get("FAKE_EWW_DAEMON_WORKS", "1") == "1":
        (state / "running").touch()
    sys.exit(0)
if command == "active-windows":
    windows = state / "windows"
    if windows.exists():
        sys.stdout.write(windows.read_text())
    sys.exit(0)
if command == "open":
    with open(state / "windows", "a", encoding="utf-8") as windows:
        windows.write(f"{args[1]}: {args[1]}\n")
    sys.exit(0)
if command == "update":
    sys.exit(int(os.environ.get("FAKE_EWW_UPDATE_EXIT", "0")))
sys.exit(0)
"""

TRICKY_TITLES = [
    "Don't forget",
    'say "hi"',
    "$HOME and ${HOME}",
    "`whoami` and $(whoami)",
    "a; rm -rf /tmp/nothing; echo b",
    "back\\slash\\n",
    "-leading dash",
    "--help",
    "ünïcødé ✓ 日本語 🎉",
    "  spaced  ",
    "*glob* ?",
    "pipe | and & amp > redirect <",
]


@pytest.fixture
def env(db_file, tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    state = tmp_path / "eww-state"
    state.mkdir()
    todo = bin_dir / "steady"
    todo.write_text(f'#!/usr/bin/env bash\nexec "{sys.executable}" -m todo_app "$@"\n')
    todo.chmod(0o755)
    eww = bin_dir / "eww"
    eww.write_text(FAKE_EWW.replace("#!/usr/bin/env python3", f"#!{sys.executable}", 1))
    eww.chmod(0o755)
    environ = dict(os.environ)
    environ.update(
        STEADY_BIN=str(todo),
        EWW_BIN=str(eww),
        FAKE_EWW_STATE=str(state),
        STEADY_DB=str(db_file),
        EWW_LAUNCH_TIMEOUT="1",
    )
    return {
        "environ": environ,
        "state": state,
        "todo": todo,
        "eww": eww,
        "tmp": tmp_path,
    }


def run(script, *args, env, stdin=None, cwd=None):
    return subprocess.run(
        [str(script), *args],
        input=stdin,
        capture_output=True,
        check=False,
        text=True,
        encoding="utf-8",
        env=env["environ"],
        cwd=cwd or env["tmp"],
        timeout=30,
    )


def eww_calls(env):
    log = env["state"] / "log.jsonl"
    if not log.exists():
        return []
    return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]


def list_json(env):
    result = subprocess.run(
        [str(env["todo"]), "list", "--json"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env["environ"],
        check=True,
    )
    return result.stdout.rstrip("\n")


def lists_json(env):
    result = subprocess.run(
        [str(env["todo"]), "lists", "--json"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env["environ"],
        check=True,
    )
    return result.stdout.rstrip("\n")


def state_json(env):
    result = subprocess.run(
        [str(env["todo"]), "state"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env["environ"],
        check=True,
    )
    return result.stdout.rstrip("\n")


def titles(env):
    return [task["title"] for task in json.loads(list_json(env))]


def lists(env):
    return json.loads(lists_json(env))


def list_names(env):
    return [item["name"] for item in lists(env)]


def active_list(env):
    return next(item for item in lists(env) if item["active"])


def assert_refreshed(env, eww_dir=EWW_DIR):
    calls = [c for c in eww_calls(env) if "update" in c]
    assert calls, "no eww update call"
    payload = state_json(env)
    assert payload.startswith(
        f'{{"tasks":{list_json(env)},"lists":{lists_json(env)},"stats":'
    )
    assert list(json.loads(payload)) == ["tasks", "lists", "stats"]
    assert calls[-1] == ["--config", str(eww_dir), "update", f"state={payload}"]


def refreshed_state(env):
    call = [c for c in eww_calls(env) if "update" in c][-1]
    assert len(call) == 4 and call[3].startswith("state=")
    return json.loads(call[3][len("state=") :])


@pytest.mark.parametrize("script", SCRIPTS, ids=lambda p: p.name)
def test_scripts_parse_and_are_executable(script):
    assert os.access(script, os.X_OK)
    assert script.read_text().startswith("#!/usr/bin/env bash\n")
    subprocess.run(["bash", "-n", str(script)], check=True)


@pytest.mark.parametrize("script", SCRIPTS, ids=lambda p: p.name)
def test_scripts_have_no_comments(script):
    lines = script.read_text().splitlines()
    assert not [line for line in lines[1:] if line.lstrip().startswith("#")]


@pytest.mark.parametrize("title", TRICKY_TITLES)
def test_add_title_as_argument_is_literal(env, title):
    result = run(ACTION, "add", title, env=env)
    assert result.returncode == 0, result.stderr
    assert result.stdout == ""
    assert titles(env) == [title.strip()]
    assert_refreshed(env)
    assert [t["title"] for t in refreshed_state(env)["tasks"]] == [title.strip()]


@pytest.mark.parametrize("title", TRICKY_TITLES)
def test_add_title_from_stdin_is_literal(env, title):
    result = run(ACTION, "add", env=env, stdin=title + "\n")
    assert result.returncode == 0, result.stderr
    assert titles(env) == [title.strip()]
    assert_refreshed(env)
    assert [t["title"] for t in refreshed_state(env)["tasks"]] == [title.strip()]


def test_add_stdin_strips_only_trailing_newlines(env):
    result = run(ACTION, "add", env=env, stdin="heredoc 'title' $HOME\n\n\n")
    assert result.returncode == 0, result.stderr
    assert titles(env) == ["heredoc 'title' $HOME"]


def test_add_via_sh_heredoc_like_eww(env):
    raw = 'Don\'t `touch pwned` $(touch pwned2) "q"'
    command = f"{ACTION} add <<'EWW_TODO_EOF'\n{raw}\nEWW_TODO_EOF"
    result = subprocess.run(
        ["/bin/sh", "-c", command],
        capture_output=True,
        check=False,
        text=True,
        env=env["environ"],
        cwd=env["tmp"],
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert titles(env) == [raw]
    assert not (env["tmp"] / "pwned").exists()
    assert not (env["tmp"] / "pwned2").exists()
    assert_refreshed(env)


def test_add_empty_title_fails_but_refreshes(env):
    result = run(ACTION, "add", "", env=env)
    assert result.returncode == 1
    assert "steady: error:" in result.stderr
    assert titles(env) == []
    assert_refreshed(env)


def test_toggle_and_delete(env):
    run(ACTION, "add", "one", env=env)
    run(ACTION, "add", "two", env=env)
    tasks = json.loads(list_json(env))
    first = str(tasks[0]["id"])

    result = run(ACTION, "toggle", first, env=env)
    assert result.returncode == 0, result.stderr
    assert result.stdout == ""
    assert json.loads(list_json(env))[0]["done"] is True
    assert_refreshed(env)

    result = run(ACTION, "delete", first, env=env)
    assert result.returncode == 0, result.stderr
    assert [t["title"] for t in json.loads(list_json(env))] == ["two"]
    assert_refreshed(env)


@pytest.mark.parametrize("command", ["toggle", "delete"])
def test_missing_id_returns_1_and_still_refreshes(env, command):
    run(ACTION, "add", "keep", env=env)
    before = len(eww_calls(env))
    result = run(ACTION, command, "999", env=env)
    assert result.returncode == 1
    assert "steady: error:" in result.stderr
    assert len(eww_calls(env)) == before + 1
    assert_refreshed(env)


def test_refresh_only(env):
    run(ACTION, "add", "x", env=env)
    before = len(eww_calls(env))
    result = run(ACTION, "refresh", env=env)
    assert result.returncode == 0, result.stderr
    assert len(eww_calls(env)) == before + 1
    assert_refreshed(env)


def test_refresh_of_empty_db(env):
    result = run(ACTION, "refresh", env=env)
    assert result.returncode == 0, result.stderr
    call = eww_calls(env)[-1]
    assert call[:3] == ["--config", str(EWW_DIR), "update"]
    assert call[3] == f"state={state_json(env)}"
    assert call[3].startswith(
        'state={"tasks":[],"lists":[{"id":1,"name":"Inbox","active":true}],"stats":'
    )


def test_refresh_skipped_when_todo_fails(env):
    failing = env["tmp"] / "bin" / "failing-todo"
    failing.write_text("#!/usr/bin/env bash\necho 'steady: error: boom' >&2\nexit 3\n")
    failing.chmod(0o755)
    env["environ"]["STEADY_BIN"] = str(failing)
    result = run(ACTION, "toggle", "1", env=env)
    assert result.returncode == 3
    assert "boom" in result.stderr
    assert eww_calls(env) == []
    result = run(ACTION, "refresh", env=env)
    assert result.returncode == 3
    assert "boom" in result.stderr
    assert eww_calls(env) == []


def test_eww_update_failure_does_not_change_exit_code(env):
    env["environ"]["FAKE_EWW_UPDATE_EXIT"] = "1"
    result = run(ACTION, "add", "ok", env=env)
    assert result.returncode == 0
    assert titles(env) == ["ok"]
    assert_refreshed(env)


@pytest.mark.parametrize(
    "args",
    [
        [],
        ["bogus"],
        ["toggle"],
        ["toggle", "abc"],
        ["toggle", "-1"],
        ["toggle", "1", "2"],
        ["delete"],
        ["delete", "1x"],
        ["add", "a", "b"],
        ["refresh", "extra"],
        ["remove"],
        ["remove", "x"],
        ["remove", "1", "2"],
        ["switch"],
        ["switch", "Inbox"],
        ["switch", " 1"],
        ["switch", "1", "2"],
        ["list-delete"],
        ["list-delete", "-1"],
        ["list-delete", "1.0"],
        ["list-delete", "1", "2"],
        ["list-new", "a", "b"],
        ["list-rename"],
        ["list-rename", "Inbox", "x"],
        ["list-rename", "1x"],
        ["list-rename", "1", "a", "b"],
        ["lists"],
        ["list"],
    ],
)
def test_bad_usage_exits_2_without_side_effects(env, args):
    result = run(ACTION, *args, env=env, stdin="")
    assert result.returncode == 2
    assert "usage" in result.stderr
    assert eww_calls(env) == []


def make_list(env, name):
    result = run(ACTION, "list-new", name, env=env)
    assert result.returncode == 0, result.stderr
    return next(item["id"] for item in lists(env) if item["name"] == name)


def task_id(env, title):
    return next(
        task["id"] for task in json.loads(list_json(env)) if task["title"] == title
    )


def test_remove_unlinks_shared_task(env):
    run(ACTION, "add", "shared", env=env)
    make_list(env, "Work")
    run(ACTION, "add", "shared", env=env)
    tid = str(task_id(env, "shared"))
    assert json.loads(list_json(env))[0]["shared"] is True
    result = run(ACTION, "remove", tid, env=env)
    assert result.returncode == 0, result.stderr
    assert result.stdout == ""
    assert titles(env) == []
    assert_refreshed(env)
    run(ACTION, "switch", "1", env=env)
    assert titles(env) == ["shared"]
    assert json.loads(list_json(env))[0]["shared"] is False


def test_remove_deletes_unshared_task(env):
    run(ACTION, "add", "solo", env=env)
    result = run(ACTION, "remove", str(task_id(env, "solo")), env=env)
    assert result.returncode == 0, result.stderr
    assert titles(env) == []
    assert_refreshed(env)


def test_remove_task_not_in_active_list_fails_and_refreshes(env):
    run(ACTION, "add", "inbox only", env=env)
    tid = str(task_id(env, "inbox only"))
    make_list(env, "Work")
    before = len(eww_calls(env))
    result = run(ACTION, "remove", tid, env=env)
    assert result.returncode == 1
    assert "steady: error:" in result.stderr
    assert len(eww_calls(env)) == before + 1
    assert_refreshed(env)
    run(ACTION, "switch", "1", env=env)
    assert titles(env) == ["inbox only"]


def test_switch_changes_active_list(env):
    work = make_list(env, "Work")
    assert active_list(env)["id"] == work
    run(ACTION, "add", "in work", env=env)
    result = run(ACTION, "switch", "1", env=env)
    assert result.returncode == 0, result.stderr
    assert result.stdout == ""
    assert active_list(env)["id"] == 1
    assert titles(env) == []
    assert_refreshed(env)
    result = run(ACTION, "switch", str(work), env=env)
    assert result.returncode == 0, result.stderr
    assert titles(env) == ["in work"]
    assert_refreshed(env)


def test_switch_to_active_list_is_ok(env):
    result = run(ACTION, "switch", "1", env=env)
    assert result.returncode == 0, result.stderr
    assert active_list(env)["id"] == 1
    assert_refreshed(env)


def test_list_new_creates_and_switches(env):
    run(ACTION, "add", "inbox task", env=env)
    result = run(ACTION, "list-new", "Work", env=env)
    assert result.returncode == 0, result.stderr
    assert result.stdout == ""
    assert list_names(env) == ["Inbox", "Work"]
    assert active_list(env)["name"] == "Work"
    assert titles(env) == []
    assert_refreshed(env)


def test_list_new_from_stdin_strips_only_trailing_newlines(env):
    result = run(ACTION, "list-new", env=env, stdin="Home 'x' $HOME\n\n\n")
    assert result.returncode == 0, result.stderr
    assert active_list(env)["name"] == "Home 'x' $HOME"
    assert_refreshed(env)


@pytest.mark.parametrize("name", TRICKY_TITLES)
def test_list_new_name_as_argument_is_literal(env, name):
    result = run(ACTION, "list-new", name, env=env)
    assert result.returncode == 0, result.stderr
    assert list_names(env) == ["Inbox", name.strip()]
    assert active_list(env)["name"] == name.strip()
    assert_refreshed(env)
    assert [i["name"] for i in refreshed_state(env)["lists"]] == ["Inbox", name.strip()]


@pytest.mark.parametrize("name", TRICKY_TITLES)
def test_list_new_name_from_stdin_is_literal(env, name):
    result = run(ACTION, "list-new", env=env, stdin=name + "\n")
    assert result.returncode == 0, result.stderr
    assert list_names(env) == ["Inbox", name.strip()]
    assert_refreshed(env)


def test_list_new_via_sh_heredoc_like_eww(env):
    raw = "Don't `touch pwned` $(touch pwned2)"
    command = f"{ACTION} list-new <<'EWW_TODO_EOF'\n{raw}\nEWW_TODO_EOF"
    result = subprocess.run(
        ["/bin/sh", "-c", command],
        capture_output=True,
        check=False,
        text=True,
        env=env["environ"],
        cwd=env["tmp"],
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert active_list(env)["name"] == raw
    assert not (env["tmp"] / "pwned").exists()
    assert not (env["tmp"] / "pwned2").exists()
    assert_refreshed(env)


@pytest.mark.parametrize(
    "name",
    ["", "   ", "x" * 41, "inbox"],
    ids=["empty", "blank", "too-long", "duplicate"],
)
def test_list_new_invalid_name_fails_and_refreshes(env, name):
    result = run(ACTION, "list-new", name, env=env)
    assert result.returncode == 1
    assert "steady: error:" in result.stderr
    assert list_names(env) == ["Inbox"]
    assert active_list(env)["id"] == 1
    assert_refreshed(env)


def test_list_new_empty_stdin_fails_and_refreshes(env):
    result = run(ACTION, "list-new", env=env, stdin="")
    assert result.returncode == 1
    assert list_names(env) == ["Inbox"]
    assert_refreshed(env)


def test_list_new_name_of_40_chars(env):
    name = "y" * 40
    result = run(ACTION, "list-new", env=env, stdin=name + "\n")
    assert result.returncode == 0, result.stderr
    assert active_list(env)["name"] == name


def test_list_rename_from_argument(env):
    work = make_list(env, "Work")
    result = run(ACTION, "list-rename", str(work), "Office", env=env)
    assert result.returncode == 0, result.stderr
    assert result.stdout == ""
    assert list_names(env) == ["Inbox", "Office"]
    assert_refreshed(env)


def test_list_rename_inbox_from_stdin(env):
    result = run(ACTION, "list-rename", "1", env=env, stdin="Home\n\n")
    assert result.returncode == 0, result.stderr
    assert list_names(env) == ["Home"]
    assert_refreshed(env)


@pytest.mark.parametrize("name", TRICKY_TITLES)
def test_list_rename_name_as_argument_is_literal(env, name):
    result = run(ACTION, "list-rename", "1", name, env=env)
    assert result.returncode == 0, result.stderr
    assert list_names(env) == [name.strip()]
    assert_refreshed(env)
    assert [i["name"] for i in refreshed_state(env)["lists"]] == [name.strip()]


@pytest.mark.parametrize("name", TRICKY_TITLES)
def test_list_rename_name_from_stdin_is_literal(env, name):
    result = run(ACTION, "list-rename", "1", env=env, stdin=name + "\n")
    assert result.returncode == 0, result.stderr
    assert list_names(env) == [name.strip()]
    assert_refreshed(env)


def test_list_rename_case_only_change(env):
    result = run(ACTION, "list-rename", "1", "INBOX", env=env)
    assert result.returncode == 0, result.stderr
    assert list_names(env) == ["INBOX"]


@pytest.mark.parametrize(
    "args",
    [["999", "x"], ["1", ""], ["1", "z" * 41], ["1", "work"]],
    ids=["unknown-id", "empty", "too-long", "duplicate"],
)
def test_list_rename_failure_refreshes(env, args):
    make_list(env, "Work")
    before = len(eww_calls(env))
    result = run(ACTION, "list-rename", *args, env=env)
    assert result.returncode == 1
    assert "steady: error:" in result.stderr
    assert list_names(env) == ["Inbox", "Work"]
    assert len(eww_calls(env)) == before + 1
    assert_refreshed(env)


def test_list_delete_deletes_list_and_its_tasks(env):
    run(ACTION, "add", "shared", env=env)
    work = make_list(env, "Work")
    run(ACTION, "add", "shared", env=env)
    run(ACTION, "add", "work only", env=env)
    run(ACTION, "switch", "1", env=env)
    result = run(ACTION, "list-delete", str(work), env=env)
    assert result.returncode == 0, result.stderr
    assert result.stdout == ""
    assert list_names(env) == ["Inbox"]
    assert titles(env) == ["shared"]
    assert json.loads(list_json(env))[0]["shared"] is False
    assert_refreshed(env)


def test_list_delete_active_list_switches_to_inbox(env):
    run(ACTION, "add", "inbox task", env=env)
    work = make_list(env, "Work")
    result = run(ACTION, "list-delete", str(work), env=env)
    assert result.returncode == 0, result.stderr
    assert active_list(env)["id"] == 1
    assert titles(env) == ["inbox task"]
    assert_refreshed(env)


@pytest.mark.parametrize("list_id", ["1", "999"], ids=["inbox", "unknown"])
def test_list_delete_failure_refreshes(env, list_id):
    before = len(eww_calls(env))
    result = run(ACTION, "list-delete", list_id, env=env)
    assert result.returncode == 1
    assert "steady: error:" in result.stderr
    assert list_names(env) == ["Inbox"]
    assert len(eww_calls(env)) == before + 1
    assert_refreshed(env)


@pytest.mark.parametrize(
    "args",
    [["remove", "999"], ["switch", "999"]],
    ids=["remove", "switch"],
)
def test_unknown_id_returns_1_and_still_refreshes(env, args):
    before = len(eww_calls(env))
    result = run(ACTION, *args, env=env)
    assert result.returncode == 1
    assert "steady: error:" in result.stderr
    assert active_list(env)["id"] == 1
    assert len(eww_calls(env)) == before + 1
    assert_refreshed(env)


def fake_todo(env, failing):
    real = env["todo"]
    record = env["tmp"] / "todo-calls.log"
    script = env["tmp"] / "bin" / "partial-todo"
    script.write_text(
        "#!/usr/bin/env bash\n"
        f'printf "%s\\n" "$*" >> "{record}"\n'
        f'if [ "$*" = "{failing}" ]; then echo "steady: error: boom" >&2; exit 4; fi\n'
        f'exec "{real}" "$@"\n'
    )
    script.chmod(0o755)
    env["environ"]["STEADY_BIN"] = str(script)
    return record


def test_refresh_runs_todo_state_once(env):
    record = fake_todo(env, "never")
    result = run(ACTION, "add", "x", env=env)
    assert result.returncode == 0, result.stderr
    assert record.read_text().splitlines() == ["add -- x", "state"]
    record.write_text("")
    result = run(ACTION, "refresh", env=env)
    assert result.returncode == 0, result.stderr
    assert record.read_text().splitlines() == ["state"]
    assert len([c for c in eww_calls(env) if "update" in c]) == 2


def test_state_failure_skips_update_and_returns_todo_code(env):
    run(ACTION, "add", "x", env=env)
    fake_todo(env, "state")
    before = len(eww_calls(env))
    result = run(ACTION, "refresh", env=env)
    assert result.returncode == 4
    assert "boom" in result.stderr
    assert eww_calls(env)[before:] == []
    result = run(ACTION, "add", "y", env=env)
    assert result.returncode == 0, result.stderr
    assert "boom" in result.stderr
    assert eww_calls(env)[before:] == []
    assert titles(env) == ["x", "y"]


@pytest.mark.parametrize(
    "args",
    [["add", "x"], ["toggle", "999"], ["delete", "999"]],
    ids=["add", "toggle", "delete"],
)
def test_existing_verbs_refresh_lists_too(env, args):
    make_list(env, "Work")
    before = len(eww_calls(env))
    run(ACTION, *args, env=env)
    new = eww_calls(env)[before:]
    assert len(new) == 1
    assert new[0] == ["--config", str(EWW_DIR), "update", f"state={state_json(env)}"]
    assert "Work" in [i["name"] for i in refreshed_state(env)["lists"]]


def test_action_resolves_dir_through_symlink_and_other_cwd(env):
    link_dir = env["tmp"] / "elsewhere"
    link_dir.mkdir()
    link = link_dir / "act"
    link.symlink_to(ACTION)
    other = env["tmp"] / "cwd"
    other.mkdir()
    result = run(link, "add", "via link", env=env, cwd=other)
    assert result.returncode == 0, result.stderr
    assert_refreshed(env, EWW_DIR)


def test_action_uses_copied_dir(env):
    copy_dir = env["tmp"] / "dir with space"
    copy_dir.mkdir()
    shutil.copy2(ACTION, copy_dir / "action.sh")
    result = run(copy_dir / "action.sh", "add", "copied", env=env)
    assert result.returncode == 0, result.stderr
    assert_refreshed(env, copy_dir)


def commands(env):
    return [call[2:] for call in eww_calls(env)]


def test_launch_starts_daemon_and_opens_window(env):
    result = run(LAUNCH, env=env)
    assert result.returncode == 0, result.stderr
    assert all(call[:2] == ["--config", str(EWW_DIR)] for call in eww_calls(env))
    seen = [c[0] for c in commands(env)]
    assert seen.count("daemon") == 1
    assert seen.index("daemon") > seen.index("ping")
    assert commands(env)[-1] == ["open", "steady"]
    assert seen.count("open") == 1


def test_launch_is_idempotent(env):
    assert run(LAUNCH, env=env).returncode == 0
    first = len(eww_calls(env))
    result = run(LAUNCH, env=env)
    assert result.returncode == 0, result.stderr
    second = [c[0] for c in commands(env)[first:]]
    assert "daemon" not in second
    assert "open" not in second
    assert second == ["ping", "active-windows"]


def test_launch_with_running_daemon_opens_closed_window(env):
    (env["state"] / "running").touch()
    result = run(LAUNCH, env=env)
    assert result.returncode == 0, result.stderr
    seen = [c[0] for c in commands(env)]
    assert "daemon" not in seen
    assert commands(env)[-1] == ["open", "steady"]


def test_launch_does_not_reopen_other_format(env):
    (env["state"] / "running").touch()
    (env["state"] / "windows").write_text("bar: bar\nsteady: steady\n")
    result = run(LAUNCH, env=env)
    assert result.returncode == 0, result.stderr
    assert "open" not in [c[0] for c in commands(env)]


def test_launch_opens_when_only_similar_window_is_open(env):
    (env["state"] / "running").touch()
    (env["state"] / "windows").write_text("steady-old: steady-old\n")
    result = run(LAUNCH, env=env)
    assert result.returncode == 0, result.stderr
    assert commands(env)[-1] == ["open", "steady"]


def test_launch_fails_when_daemon_never_answers(env):
    env["environ"]["FAKE_EWW_DAEMON_WORKS"] = "0"
    result = run(LAUNCH, env=env)
    assert result.returncode != 0
    assert "daemon" in result.stderr
    seen = [c[0] for c in commands(env)]
    assert seen.count("daemon") == 1
    assert "open" not in seen
    assert seen.count("ping") >= 2


def test_launch_through_symlink(env):
    link = env["tmp"] / "launch-link"
    link.symlink_to(LAUNCH)
    other = env["tmp"] / "cwd"
    other.mkdir()
    result = run(link, env=env, cwd=other)
    assert result.returncode == 0, result.stderr
    assert all(call[:2] == ["--config", str(EWW_DIR)] for call in eww_calls(env))


def read_desktop(path):
    entries = {}
    lines = path.read_text().splitlines()
    assert lines[0] == "[Desktop Entry]"
    for line in lines[1:]:
        key, _, value = line.partition("=")
        entries[key] = value
    return entries


def test_install_autostart_writes_desktop_file(env):
    config = env["tmp"] / "xdg"
    env["environ"]["XDG_CONFIG_HOME"] = str(config)
    result = run(INSTALL, env=env)
    assert result.returncode == 0, result.stderr
    target = config / "autostart" / "steady.desktop"
    assert result.stdout == f"{target}\n"
    entries = read_desktop(target)
    assert entries["Type"] == "Application"
    assert entries["Name"] == "Steady"
    assert entries["Exec"] == str(LAUNCH)
    assert Path(entries["Exec"]).is_absolute()
    assert not [
        line for line in target.read_text().splitlines() if line.startswith("#")
    ]


def test_install_autostart_is_idempotent(env):
    config = env["tmp"] / "xdg"
    env["environ"]["XDG_CONFIG_HOME"] = str(config)
    run(INSTALL, env=env)
    target = config / "autostart" / "steady.desktop"
    first = target.read_text()
    result = run(INSTALL, env=env, cwd=env["tmp"] / "bin")
    assert result.returncode == 0
    assert target.read_text() == first


def test_install_autostart_defaults_to_home_config(env):
    home = env["tmp"] / "home"
    home.mkdir()
    env["environ"].pop("XDG_CONFIG_HOME", None)
    env["environ"]["HOME"] = str(home)
    result = run(INSTALL, env=env)
    assert result.returncode == 0, result.stderr
    target = home / ".config" / "autostart" / "steady.desktop"
    assert result.stdout == f"{target}\n"
    assert read_desktop(target)["Exec"] == str(LAUNCH)


def test_install_autostart_quotes_unusual_path(env):
    copy_dir = env["tmp"] / 'my "eww" dir $x'
    copy_dir.mkdir()
    shutil.copy2(INSTALL, copy_dir / "install-autostart.sh")
    config = env["tmp"] / "xdg"
    env["environ"]["XDG_CONFIG_HOME"] = str(config)
    result = run(copy_dir / "install-autostart.sh", env=env)
    assert result.returncode == 0, result.stderr
    exec_value = read_desktop(config / "autostart" / "steady.desktop")["Exec"]
    unescaped = exec_value.replace("\\\\", "\\")
    assert unescaped.startswith('"') and unescaped.endswith('"')
    inner = unescaped[1:-1]
    literal = (
        inner.replace('\\"', '"')
        .replace("\\$", "$")
        .replace("\\`", "`")
        .replace("\\\\", "\\")
    )
    assert literal == str(copy_dir / "launch.sh")


def test_list_verbs_use_ids_even_when_a_list_is_named_like_an_id(env):
    work = make_list(env, "Work")
    digits = make_list(env, str(work))
    run(ACTION, "switch", "1", env=env)
    result = run(ACTION, "switch", str(work), env=env)
    assert result.returncode == 0, result.stderr
    assert active_list(env)["id"] == work
    result = run(ACTION, "list-rename", str(work), "Office", env=env)
    assert result.returncode == 0, result.stderr
    assert list_names(env) == ["Inbox", "Office", str(work)]
    result = run(ACTION, "list-delete", str(work), env=env)
    assert result.returncode == 0, result.stderr
    assert list_names(env) == ["Inbox", str(work)]
    assert digits != work
