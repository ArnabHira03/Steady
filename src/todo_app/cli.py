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

    list_parser = subparsers.add_parser("list")
    list_parser.add_argument("--json", action="store_true")

    return parser


def run(conn, args: argparse.Namespace, today: str) -> list[str]:
    with db.transaction(conn):
        repository.ensure_active_list_activated(conn, today)
        if args.command == "add":
            task = repository.add_task(conn, args.title, today)
            return [f"Added {task.id}: {task.title}"]
        if args.command == "update":
            task = repository.update_task(conn, args.id, args.title, today)
            return [f"Updated {task.id}: {task.title}"]
        if args.command == "toggle":
            task = repository.toggle_task(conn, args.id, today)
            return [f"Toggled {task.id}: {'done' if task.done else 'not done'}"]
        if args.command == "delete":
            repository.delete_task(conn, args.id)
            return [f"Deleted {args.id}"]
        tasks = repository.list_tasks(conn, today)
    if args.json:
        payload = [{"id": t.id, "title": t.title, "done": t.done} for t in tasks]
        return [json.dumps(payload, separators=(",", ":"), ensure_ascii=False)]
    if not tasks:
        return ["No tasks."]
    width = len(str(max(t.id for t in tasks)))
    return [f"{t.id:>{width}}  [{'x' if t.done else ' '}] {t.title}" for t in tasks]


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
