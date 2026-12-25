import argparse
import json
import math
import os
import signal
import sqlite3
import sys
import time
from collections.abc import Callable
from contextlib import closing
from datetime import date

from todo_app import db, repository, stats
from todo_app.repository import TodoError


def today() -> str:
    return date.today().isoformat()


def task_items(tasks) -> list[dict]:
    return [
        {"id": t.id, "title": t.title, "done": t.done, "shared": t.shared}
        for t in tasks
    ]


def list_items(lists) -> list[dict]:
    return [{"id": l.id, "name": l.name, "active": l.active} for l in lists]


def to_json(value) -> str:
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False)


def state_line(conn, today: str) -> str:
    return to_json(
        {
            "tasks": task_items(repository.list_tasks(conn, today)),
            "lists": list_items(repository.list_lists(conn)),
            "stats": stats.stats_payload(conn, today),
        }
    )


def read_state(conn, today: str) -> str:
    with db.transaction(conn):
        repository.ensure_active_list_activated(conn, today)
        return state_line(conn, today)


def _positive_interval(text: str) -> float:
    try:
        value = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"invalid interval: {text!r}") from None
    if not math.isfinite(value) or value <= 0:
        raise argparse.ArgumentTypeError(f"interval must be a number > 0: {text!r}")
    return value


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="steady")
    subparsers = parser.add_subparsers(dest="command", required=True)

    add = subparsers.add_parser("add")
    add.add_argument("title")

    update = subparsers.add_parser("update")
    update.add_argument("id", type=int)
    update.add_argument("title")

    toggle = subparsers.add_parser("toggle")
    toggle.add_argument("id", type=int)

    delete = subparsers.add_parser("delete")
    delete.add_argument("id", type=int)

    remove = subparsers.add_parser("remove")
    remove.add_argument("id", type=int)

    switch = subparsers.add_parser("switch")
    switch.add_argument("--id", action="store_true")
    switch.add_argument("list")

    list_parser = subparsers.add_parser("list")
    list_parser.add_argument("--json", action="store_true")

    subparsers.add_parser("state")

    stats_parser = subparsers.add_parser("stats")
    stats_parser.add_argument("--range", choices=("week", "month"), default="week")
    stats_parser.add_argument("--json", action="store_true")

    watch = subparsers.add_parser("watch")
    watch.add_argument("--interval", type=_positive_interval, default=1.0)

    lists = subparsers.add_parser("lists")
    lists.add_argument("--json", action="store_true")
    lists_sub = lists.add_subparsers(dest="lists_command")

    lists_new = lists_sub.add_parser("new")
    lists_new.add_argument("name")

    lists_rename = lists_sub.add_parser("rename")
    lists_rename.add_argument("--id", action="store_true")
    lists_rename.add_argument("list")
    lists_rename.add_argument("name")

    lists_delete = lists_sub.add_parser("delete")
    lists_delete.add_argument("--id", action="store_true")
    lists_delete.add_argument("list")

    return parser


def _plural(count: int, word: str) -> str:
    return f"{count} {word}{'' if count == 1 else 's'}"


def _run_lists(conn, args: argparse.Namespace, today: str) -> list[str]:
    if args.lists_command == "new":
        created = repository.create_list(conn, args.name, today)
        return [f"Created list {created.id}: {created.name}"]
    if args.lists_command == "rename":
        target = repository.resolve_list(conn, args.list, by_id=args.id)
        renamed = repository.rename_list(conn, target.id, args.name)
        return [f"Renamed list {renamed.id}: {renamed.name}"]
    if args.lists_command == "delete":
        target = repository.resolve_list(conn, args.list, by_id=args.id)
        deleted, count = repository.delete_list(conn, target.id, today)
        return [
            (
                f"Deleted list {deleted.id}: {deleted.name} "
                f"({_plural(count, 'task')} deleted)"
            )
        ]
    lists = repository.list_lists(conn)
    if args.json:
        return [to_json(list_items(lists))]
    width = len(str(max(l.id for l in lists)))
    return [f"{'*' if l.active else ' '} {l.id:>{width}}  {l.name}" for l in lists]


def _percent(rate: int | None) -> str:
    return "—" if rate is None else f"{rate}%"


def _run_stats(conn, args: argparse.Namespace, today: str) -> list[str]:
    if args.range == "month":
        result = stats.month_stats(conn, today)
    else:
        result = stats.week_stats(conn, today)
    streak = stats.streaks(conn, today)
    if args.json:
        return [to_json({**result, "streak": streak})]
    lines = [
        f"{result['label']} ({result['from']} to {result['to']})",
        (
            f"{_percent(result['rate'])}  {result['done']}/{result['tracked']} done  "
            f"{result['active_days']}/{result['days']} active days"
        ),
        f"streak {streak['current']} · best {streak['best']}",
    ]
    if not result["tasks"]:
        return [*lines, "No data yet."]
    counts = [f"{t['done']}/{t['tracked']}" for t in result["tasks"]]
    width = max(len(c) for c in counts)
    return [
        *lines,
        *(
            f"{_percent(t['rate']):>4}  {c:>{width}}  {t['title']}"
            for t, c in zip(result["tasks"], counts)
        ),
    ]


def _run_tasks(conn, args: argparse.Namespace, today: str) -> list[str]:
    if args.command == "add":
        task, linked = repository.add_or_link_task(conn, args.title, today)
        return [f"{'Linked' if linked else 'Added'} {task.id}: {task.title}"]
    if args.command == "update":
        task = repository.update_task(conn, args.id, args.title, today)
        return [f"Updated {task.id}: {task.title}"]
    if args.command == "toggle":
        task = repository.toggle_task(conn, args.id, today)
        return [f"Toggled {task.id}: {'done' if task.done else 'not done'}"]
    if args.command == "delete":
        repository.delete_task(conn, args.id)
        return [f"Deleted {args.id}"]
    if args.command == "remove":
        task, deleted = repository.remove_task(conn, args.id, today)
        return [f"{'Deleted' if deleted else 'Removed'} {task.id}: {task.title}"]
    if args.command == "switch":
        target = repository.resolve_list(conn, args.list, by_id=args.id)
        switched = repository.switch_list(conn, target.id, today)
        return [f"Switched to {switched.name}"]
    if args.command == "state":
        return [state_line(conn, today)]
    tasks = repository.list_tasks(conn, today)
    if args.json:
        return [to_json(task_items(tasks))]
    if not tasks:
        return ["No tasks."]
    width = len(str(max(t.id for t in tasks)))
    return [f"{t.id:>{width}}  [{'x' if t.done else ' '}] {t.title}" for t in tasks]


def run(conn, args: argparse.Namespace, today: str) -> list[str]:
    with db.transaction(conn):
        repository.ensure_active_list_activated(conn, today)
        if args.command == "lists":
            return _run_lists(conn, args, today)
        if args.command == "stats":
            return _run_stats(conn, args, today)
        return _run_tasks(conn, args, today)


def _print_error(exc: Exception) -> None:
    try:
        print(f"steady: error: {exc}", file=sys.stderr, flush=True)
    except (OSError, ValueError):
        pass


def watch_loop(
    conn,
    interval: float,
    emit: Callable[[str], None],
    stop: Callable[[], bool] = lambda: False,
    sleep: Callable[[float], None] = time.sleep,
) -> None:
    seen = None
    last_line = None
    while not stop():
        current = (conn.execute("PRAGMA data_version").fetchone()[0], today())
        if current != seen:
            seen = current
            try:
                line = read_state(conn, current[1])
            except (TodoError, sqlite3.Error) as exc:
                _print_error(exc)
            else:
                if line != last_line:
                    emit(line)
                    last_line = line
        sleep(interval)


def _emit_stdout(line: str) -> None:
    sys.stdout.write(line + "\n")
    sys.stdout.flush()


def _raise_interrupt(signum, frame) -> None:
    raise KeyboardInterrupt


def _silence_stdout() -> None:
    try:
        devnull = os.open(os.devnull, os.O_WRONLY)
        os.dup2(devnull, sys.stdout.fileno())
        os.close(devnull)
    except (OSError, ValueError):
        pass


def _main_watch(interval: float) -> int:
    signal.signal(signal.SIGTERM, _raise_interrupt)
    try:
        try:
            conn = db.connect()
        except (TodoError, sqlite3.Error) as exc:
            _print_error(exc)
            return 1
        with closing(conn):
            watch_loop(conn, interval, _emit_stdout)
    except KeyboardInterrupt:
        return 0
    except BrokenPipeError:
        _silence_stdout()
        return 0
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "watch":
        return _main_watch(args.interval)
    try:
        with closing(db.connect()) as conn:
            lines = run(conn, args, today())
    except TodoError as exc:
        print(f"steady: error: {exc}", file=sys.stderr)
        return 1
    for line in lines:
        print(line)
    return 0
