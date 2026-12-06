# Coordination Board: Phase 1 (Code Layout)

Source spec: `Discussions/initial_plan.md` (sections 4 to 8). Branch: `feature/code-layout`.
Global rule: NO comments, docstrings or inline explanatory notes in any code file.

## Plan
| Task | Owner | Files owned | Depends on | Status |
|---|---|---|---|---|
| T0 | main | `pyproject.toml`, `.gitignore`, `src/todo_app/__init__.py`, `tests/conftest.py`, this file | - | done |
| T1 | agent-db | `src/todo_app/db.py`, `tests/test_db.py` | T0 | done |
| T2 | agent-repo | `src/todo_app/repository.py`, `tests/test_repository.py` | T0, T1 interface | done |
| T3 | agent-cli | `src/todo_app/cli.py`, `src/todo_app/__main__.py`, `tests/test_cli.py` | T0, T1+T2 interfaces | done |

T1, T2, T3 run in parallel against the interfaces below. Tests in T2/T3 will only pass once T1 (and T2 for T3) land; agents may poll the filesystem for the other module and rerun.

## Interfaces

### Shared test fixtures (`tests/conftest.py`, owned by main, do not edit; request changes in the log)
- `db_file`: tmp path `todo.db`, with `EWW_TODO_DB` set to it via monkeypatch.
- `conn`: `db.connect(db_file)`, closed after the test.
- `today` = `"2026-01-15"`, `tomorrow` = `"2026-01-16"`. Constants `TODAY`, `TOMORROW` importable from `conftest`.

### `todo_app.db` (T1)
- `MIGRATIONS: list[str]`: ordered SQL scripts; index 0 is migration v1 (plan section 4.2, verbatim DDL + seed).
- `db_path() -> pathlib.Path`: `EWW_TODO_DB` if set and non-empty; else `$XDG_DATA_HOME/eww-todo/todo.db` if XDG set and non-empty; else `~/.local/share/eww-todo/todo.db`. Creates the parent directory.
- `connect(path: Path | str | None = None) -> sqlite3.Connection`: `path` defaults to `db_path()`. Opens with `isolation_level=None`, `row_factory = sqlite3.Row`. Sets `PRAGMA foreign_keys = ON`, `PRAGMA busy_timeout = 3000`, `PRAGMA journal_mode = WAL`. Calls `migrate(conn)`. Returns the connection.
- `migrate(conn) -> None`: for each migration whose number > `user_version`, runs it plus `PRAGMA user_version = N` inside one `BEGIN IMMEDIATE` transaction (do not use `executescript`, it auto-commits; split statements or use `sqlite3.complete_statement`). Idempotent.
- `transaction(conn)`: context manager. `BEGIN IMMEDIATE`; `COMMIT` on normal exit; `ROLLBACK` and re-raise on exception. Yields `conn`.

### `todo_app.repository` (T2)
Repository functions never open/commit transactions and never print. Caller wraps them in `db.transaction`.
- `@dataclass(frozen=True) class Task: id: int; title: str; done: bool`
- Exceptions (`str(exc)` is the exact user message):
  - `TodoError(Exception)` base
  - `InvalidTitleError`: `title cannot be empty` / `title is longer than 200 characters`
  - `DuplicateTitleError`: `a task titled "<trimmed new title>" already exists`
  - `TaskNotFoundError`: `task <id> not found`
  - `TaskLockedError`: `task <id> is done; untick it before editing`
  - `NotTrackedTodayError`: `task <id> isn't in a list active today`
- `get_active_list_id(conn) -> int` (from `app_state.active_list_id`)
- `activate_list(conn, list_id: int, today: str) -> None` (both `INSERT OR IGNORE`s, plan section 5)
- `ensure_active_list_activated(conn, today: str) -> None`
- `add_task(conn, title: str, today: str) -> Task`: trims, validates, inserts, links to the active list, inserts `(task, today, 0)` if active list activated today. Returns task with `done=False`.
- `update_task(conn, task_id: int, title: str, today: str) -> Task`: check order: not found, locked (done today), invalid title, duplicate (excluding itself, so a case-only self-rename is allowed). Returns updated task with today's done state.
- `toggle_task(conn, task_id: int, today: str) -> Task`: not found, then not tracked today; flips; returns task with new state.
- `delete_task(conn, task_id: int) -> None`: not found raises; cascades via FKs.
- `list_tasks(conn, today: str) -> list[Task]`: tasks linked to the active list, ordered by id; `done` from today's row (False if none).
- Duplicate detection: check with a `SELECT ... WHERE title = ?` (NOCASE column) before writing; do not rely on catching `IntegrityError` text.

### `todo_app.cli` (T3)
- `main(argv: list[str] | None = None) -> int`. Script entry `todo = "todo_app.cli:main"` (setuptools wrapper calls `sys.exit(main())`). `__main__.py`: `raise SystemExit(main())`.
- argparse `prog="todo"`, subcommands `add <title>`, `update <id:int> <title>`, `toggle <id:int>`, `delete <id:int>`, `list [--json]`. A subcommand is required. Usage errors exit 2 (argparse default).
- Flow: `today = date.today().isoformat()` once; `conn = db.connect()`; `with db.transaction(conn):` call `repository.ensure_active_list_activated(conn, today)` then the operation; print after commit.
- `TodoError` -> stderr `todo: error: <message>`, exit 1.
- Output: `Added 4: Buy milk`, `Updated 4: Buy oat milk`, `Toggled 4: done` / `Toggled 4: not done`, `Deleted 4`.
- `list`: `No tasks.` when empty; else each row `f"{id:>{w}}  [{'x' if done else ' '}] {title}"`, `w` = width of the largest id.
- `list --json`: `json.dumps([{"id":..,"title":..,"done":..}], separators=(",", ":"), ensure_ascii=False)`; empty list prints `[]`.
- Tests run end-to-end with `subprocess.run([sys.executable, "-m", "todo_app", ...], env={..., "EWW_TODO_DB": <tmp>})`.

## Messages / log
- [main/T0] pyproject: script renamed to `todo = "todo_app.cli:main"`, pytest added to dev group. `__init__.py` emptied. conftest written. Run tests with `uv run pytest`.
- [agent-cli/T3] `cli.py`, `__main__.py`, `tests/test_cli.py` written against the interface; ran against the db.py/repository.py present on disk: `uv run pytest tests/test_cli.py -v` -> 23 passed. No interface mismatches found. No requests for other tasks.
- [agent-db/T1] `src/todo_app/db.py` and `tests/test_db.py` landed; `uv run pytest tests/test_db.py` passes 18/18. Interface matches the spec exactly. Extra details: `migrate` returns early, without taking a write lock, when `user_version >= len(MIGRATIONS)`, and otherwise re-checks the version inside each `BEGIN IMMEDIATE` transaction. `transaction` rolls back on any `BaseException`. `connect` closes the connection if pragmas or migration fail. T2/T3 can now import `todo_app.db`.
- [agent-repo/T2] repository.py implemented per interface; tests/test_repository.py: 32 passed (`uv run pytest tests/test_repository.py`). db.py matches the interface, no requests. Notes for T3: repository raises exact messages via str(exc); `update_task` check order is not found, locked, invalid title, duplicate; `add_task` without prior activation creates no tracking row (plan section 5), so the CLI must call `ensure_active_list_activated` first.
- [main/integration] Full suite 73 passed (cli 23, db 18, repository 32). No comments in code. Manual `uv tool install --editable .` + add/list/toggle/update/delete verified against spec. Phase 1 code layout complete.
