import json
import os
import select
import signal
import subprocess
import sys
import time
from contextlib import closing

import pytest

from todo_app import cli, db, repository

LINE_TIMEOUT = 5.0
QUIET_PERIOD = 0.6


@pytest.fixture
def env(db_file):
    return {**os.environ, "EWW_TODO_DB": str(db_file)}


@pytest.fixture
def todo(env):
    def run(*args):
        return subprocess.run(
            [sys.executable, "-m", "todo_app", *args],
            capture_output=True,
            text=True,
            env=env,
            timeout=30,
        )

    return run


class Watcher:
    def __init__(self, env, *extra):
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "todo_app", "watch", "--interval", "0.05", *extra],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
        )
        self.buffer = b""

    def _line(self, timeout):
        deadline = time.monotonic() + timeout
        while b"\n" not in self.buffer:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None
            ready, _, _ = select.select([self.proc.stdout], [], [], remaining)
            if not ready:
                return None
            chunk = os.read(self.proc.stdout.fileno(), 65536)
            assert chunk, "watch closed stdout"
            self.buffer += chunk
        line, self.buffer = self.buffer.split(b"\n", 1)
        return line.decode() + "\n"

    def next_line(self, timeout=LINE_TIMEOUT):
        line = self._line(timeout)
        assert line is not None, "no line from watch"
        return line

    def assert_quiet(self, period=QUIET_PERIOD):
        assert self._line(period) is None

    def stderr(self):
        return self.proc.stderr.read().decode()

    def stop(self):
        if self.proc.poll() is None:
            self.proc.kill()
        self.proc.wait(timeout=LINE_TIMEOUT)
        if not self.proc.stdout.closed:
            self.proc.stdout.close()
        self.proc.stderr.close()


@pytest.fixture
def watcher(env):
    started = []

    def start(*extra):
        w = Watcher(env, *extra)
        started.append(w)
        return w

    yield start
    for w in started:
        w.stop()


def test_state_prints_payload(todo):
    todo("add", "Buy milk")
    todo("lists", "new", "Work")
    todo("add", "Café ☕")
    todo("toggle", "2")
    result = todo("state")
    assert result.returncode == 0
    assert result.stderr == ""
    assert result.stdout == (
        '{"tasks":[{"id":2,"title":"Café ☕","done":true,"shared":false}],'
        '"lists":[{"id":1,"name":"Inbox","active":false},'
        '{"id":2,"name":"Work","active":true}]}\n'
    )


def test_state_matches_list_and_lists_json(todo):
    todo("add", "Buy milk")
    todo("add", "Call mom")
    todo("toggle", "2")
    todo("lists", "new", "Work")
    todo("switch", "Work")
    todo("add", "Buy milk")
    state = todo("state").stdout
    tasks = todo("list", "--json").stdout
    lists = todo("lists", "--json").stdout
    assert state == '{"tasks":' + tasks.rstrip("\n") + ',"lists":' + lists.rstrip("\n") + "}\n"
    payload = json.loads(state)
    assert payload["tasks"] == json.loads(tasks)
    assert payload["lists"] == json.loads(lists)


def test_state_rejects_extra_args(todo):
    result = todo("state", "x")
    assert result.returncode == 2
    assert result.stdout == ""


def test_state_activates_today(db_file, todo):
    assert todo("state").returncode == 0
    with closing(db.connect(db_file)) as conn:
        rows = conn.execute("SELECT list_id FROM list_activations").fetchall()
    assert [r[0] for r in rows] == [1]


@pytest.mark.parametrize("value", ["0", "-1", "-0.5", "nan", "inf", "abc"])
def test_watch_invalid_interval(todo, value):
    result = todo("watch", "--interval", value)
    assert result.returncode == 2
    assert result.stdout == ""
    assert "--interval" in result.stderr


def test_watch_first_line_equals_state(todo, watcher):
    todo("add", "Buy milk")
    todo("lists", "new", "Work")
    w = watcher()
    assert w.next_line() == todo("state").stdout


def test_watch_prints_on_cli_write(todo, watcher):
    w = watcher()
    first = w.next_line()
    assert json.loads(first)["tasks"] == []
    assert todo("add", "x").returncode == 0
    line = w.next_line()
    assert line == todo("state").stdout
    assert json.loads(line)["tasks"] == [{"id": 1, "title": "x", "done": False, "shared": False}]


def test_watch_quiet_when_nothing_changes(todo, watcher):
    w = watcher()
    w.next_line()
    w.assert_quiet()
    todo("list", "--json")
    todo("state")
    w.assert_quiet()


def test_watch_quiet_when_commit_keeps_payload(db_file, todo, watcher):
    todo("add", "Buy milk")
    w = watcher()
    w.next_line()
    with closing(db.connect(db_file)) as observer, closing(db.connect(db_file)) as conn:
        version = observer.execute("PRAGMA data_version").fetchone()[0]
        with db.transaction(conn):
            repository.toggle_task(conn, 1, cli.today())
            repository.toggle_task(conn, 1, cli.today())
        with db.transaction(conn):
            repository.rename_list(conn, 1, "Inbox")
        with db.transaction(conn):
            conn.execute("UPDATE tasks SET title = title")
        assert observer.execute("PRAGMA data_version").fetchone()[0] != version
    w.assert_quiet()
    todo("toggle", "1")
    assert json.loads(w.next_line())["tasks"][0]["done"] is True


def test_watch_exits_cleanly_when_reader_closes_pipe(todo, watcher):
    w = watcher()
    w.next_line()
    w.proc.stdout.close()
    todo("add", "x")
    assert w.proc.wait(timeout=LINE_TIMEOUT) == 0
    assert w.stderr() == ""


def test_watch_sigterm_exits_zero(watcher):
    w = watcher()
    w.next_line()
    w.proc.send_signal(signal.SIGTERM)
    assert w.proc.wait(timeout=LINE_TIMEOUT) == 0
    assert w.stderr() == ""


def test_watch_sigint_exits_zero(watcher):
    w = watcher()
    w.next_line()
    w.proc.send_signal(signal.SIGINT)
    assert w.proc.wait(timeout=LINE_TIMEOUT) == 0
    assert w.stderr() == ""


def test_watch_loop_activates_new_day(conn, today, tomorrow, monkeypatch):
    with db.transaction(conn):
        repository.ensure_active_list_activated(conn, today)
        repository.add_or_link_task(conn, "Buy milk", today)
        repository.toggle_task(conn, 1, today)
    days = iter([today, today, tomorrow, tomorrow])
    monkeypatch.setattr(cli, "today", lambda: next(days))
    emitted = []
    ticks = []
    cli.watch_loop(
        conn,
        0.01,
        emitted.append,
        stop=lambda: len(ticks) >= 4,
        sleep=ticks.append,
    )
    assert [json.loads(line)["tasks"][0]["done"] for line in emitted] == [True, False]
    rows = conn.execute(
        "SELECT date FROM list_activations WHERE list_id = 1 ORDER BY date"
    ).fetchall()
    assert [r[0] for r in rows] == [today, tomorrow]
    assert ticks == [0.01] * 4


def test_watch_loop_skips_unchanged_ticks(conn, today, monkeypatch):
    monkeypatch.setattr(cli, "today", lambda: today)
    calls = []
    real = cli.read_state

    def counting(c, t):
        calls.append(t)
        return real(c, t)

    monkeypatch.setattr(cli, "read_state", counting)
    emitted = []
    ticks = []
    cli.watch_loop(conn, 0.01, emitted.append, stop=lambda: len(ticks) >= 5, sleep=ticks.append)
    assert calls == [today]
    assert len(emitted) == 1


def test_watch_loop_error_reports_and_continues(conn, today, monkeypatch, capsys):
    monkeypatch.setattr(cli, "today", lambda: today)
    outcomes = iter([repository.TodoError("boom"), None])
    real = cli.read_state

    def flaky(c, t):
        outcome = next(outcomes)
        if outcome is not None:
            raise outcome
        return real(conn, t)

    monkeypatch.setattr(cli, "read_state", flaky)
    versions = iter([1, 1, 2, 2])

    class Conn:
        def execute(self, sql):
            assert sql == "PRAGMA data_version"
            return type("R", (), {"fetchone": lambda self: (next(versions),)})()

    emitted = []
    ticks = []
    cli.watch_loop(Conn(), 0.01, emitted.append, stop=lambda: len(ticks) >= 4, sleep=ticks.append)
    assert capsys.readouterr().err == "todo: error: boom\n"
    assert len(emitted) == 1
