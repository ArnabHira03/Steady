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
    todo = bin_dir / "todo"
    todo.write_text(f'#!/usr/bin/env bash\nexec "{sys.executable}" -m todo_app "$@"\n')
    todo.chmod(0o755)
    eww = bin_dir / "eww"
    eww.write_text(FAKE_EWW.replace("#!/usr/bin/env python3", f"#!{sys.executable}", 1))
    eww.chmod(0o755)
    environ = dict(os.environ)
    environ.update(
        TODO_BIN=str(todo),
        EWW_BIN=str(eww),
        FAKE_EWW_STATE=str(state),
        EWW_TODO_DB=str(db_file),
        EWW_LAUNCH_TIMEOUT="1",
    )
    return {"environ": environ, "state": state, "todo": todo, "eww": eww, "tmp": tmp_path}


def run(script, *args, env, stdin=None, cwd=None):
    return subprocess.run(
        [str(script), *args],
        input=stdin,
        capture_output=True,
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


def titles(env):
    return [task["title"] for task in json.loads(list_json(env))]


def assert_refreshed(env, eww_dir=EWW_DIR):
    calls = [c for c in eww_calls(env) if "update" in c]
    assert calls, "no eww update call"
    assert calls[-1] == ["--config", str(eww_dir), "update", f"tasks={list_json(env)}"]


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


@pytest.mark.parametrize("title", TRICKY_TITLES)
def test_add_title_from_stdin_is_literal(env, title):
    result = run(ACTION, "add", env=env, stdin=title + "\n")
    assert result.returncode == 0, result.stderr
    assert titles(env) == [title.strip()]
    assert_refreshed(env)


def test_add_stdin_strips_only_trailing_newlines(env):
    result = run(ACTION, "add", env=env, stdin="heredoc 'title' $HOME\n\n\n")
    assert result.returncode == 0, result.stderr
    assert titles(env) == ["heredoc 'title' $HOME"]


def test_add_via_sh_heredoc_like_eww(env):
    raw = "Don't `touch pwned` $(touch pwned2) \"q\""
    command = f"{ACTION} add <<'EWW_TODO_EOF'\n{raw}\nEWW_TODO_EOF"
    result = subprocess.run(
        ["/bin/sh", "-c", command],
        capture_output=True,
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
    assert "todo: error:" in result.stderr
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
    assert "todo: error:" in result.stderr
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
    assert eww_calls(env)[-1] == ["--config", str(EWW_DIR), "update", "tasks=[]"]


def test_refresh_skipped_when_list_fails(env):
    failing = env["tmp"] / "bin" / "failing-todo"
    failing.write_text("#!/usr/bin/env bash\necho 'todo: error: boom' >&2\nexit 3\n")
    failing.chmod(0o755)
    env["environ"]["TODO_BIN"] = str(failing)
    result = run(ACTION, "toggle", "1", env=env)
    assert result.returncode == 3
    assert "boom" in result.stderr
    assert eww_calls(env) == []
    result = run(ACTION, "refresh", env=env)
    assert result.returncode != 0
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
    ],
)
def test_bad_usage_exits_2_without_side_effects(env, args):
    result = run(ACTION, *args, env=env, stdin="")
    assert result.returncode == 2
    assert "usage" in result.stderr
    assert eww_calls(env) == []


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
    assert commands(env)[-1] == ["open", "todo"]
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
    assert commands(env)[-1] == ["open", "todo"]


def test_launch_does_not_reopen_other_format(env):
    (env["state"] / "running").touch()
    (env["state"] / "windows").write_text("bar: bar\ntodo: todo\n")
    result = run(LAUNCH, env=env)
    assert result.returncode == 0, result.stderr
    assert "open" not in [c[0] for c in commands(env)]


def test_launch_opens_when_only_similar_window_is_open(env):
    (env["state"] / "running").touch()
    (env["state"] / "windows").write_text("todo-old: todo-old\n")
    result = run(LAUNCH, env=env)
    assert result.returncode == 0, result.stderr
    assert commands(env)[-1] == ["open", "todo"]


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
    target = config / "autostart" / "eww-todo.desktop"
    assert result.stdout == f"{target}\n"
    entries = read_desktop(target)
    assert entries["Type"] == "Application"
    assert entries["Name"] == "Eww To-Do"
    assert entries["Exec"] == str(LAUNCH)
    assert Path(entries["Exec"]).is_absolute()
    assert not [line for line in target.read_text().splitlines() if line.startswith("#")]


def test_install_autostart_is_idempotent(env):
    config = env["tmp"] / "xdg"
    env["environ"]["XDG_CONFIG_HOME"] = str(config)
    run(INSTALL, env=env)
    target = config / "autostart" / "eww-todo.desktop"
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
    target = home / ".config" / "autostart" / "eww-todo.desktop"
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
    exec_value = read_desktop(config / "autostart" / "eww-todo.desktop")["Exec"]
    unescaped = exec_value.replace("\\\\", "\\")
    assert unescaped.startswith('"') and unescaped.endswith('"')
    inner = unescaped[1:-1]
    literal = inner.replace('\\"', '"').replace("\\$", "$").replace("\\`", "`").replace("\\\\", "\\")
    assert literal == str(copy_dir / "launch.sh")
