import argparse
import json
import sys
from contextlib import closing
from datetime import date

from todo_app import db, repository
from todo_app.repository import TodoError


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="todo")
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
            f"Deleted list {deleted.id}: {deleted.name} "
            f"({_plural(count, 'task')} deleted)"
        ]
    lists = repository.list_lists(conn)
    if args.json:
        payload = [{"id": l.id, "name": l.name, "active": l.active} for l in lists]
        return [json.dumps(payload, separators=(",", ":"), ensure_ascii=False)]
    width = len(str(max(l.id for l in lists)))
    return [f"{'*' if l.active else ' '} {l.id:>{width}}  {l.name}" for l in lists]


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
    tasks = repository.list_tasks(conn, today)
    if args.json:
        payload = [
            {"id": t.id, "title": t.title, "done": t.done, "shared": t.shared}
            for t in tasks
        ]
        return [json.dumps(payload, separators=(",", ":"), ensure_ascii=False)]
    if not tasks:
        return ["No tasks."]
    width = len(str(max(t.id for t in tasks)))
    return [f"{t.id:>{width}}  [{'x' if t.done else ' '}] {t.title}" for t in tasks]


def run(conn, args: argparse.Namespace, today: str) -> list[str]:
    with db.transaction(conn):
        repository.ensure_active_list_activated(conn, today)
        if args.command == "lists":
            return _run_lists(conn, args, today)
        return _run_tasks(conn, args, today)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    today = date.today().isoformat()
    try:
        with closing(db.connect()) as conn:
            lines = run(conn, args, today)
    except TodoError as exc:
        print(f"todo: error: {exc}", file=sys.stderr)
        return 1
    for line in lines:
        print(line)
    return 0
