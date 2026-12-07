# Eww To-Do Widget: Initial Plan

## 1. Goal and scope
- An always-visible desktop to-do widget built on Eww, running on Fedora 44 with KDE Plasma 6.8 on Wayland.
- The backend comes first, with a minimal UI. Visual design work comes later.
- The storage design supports multiple lists from day one. The list-management UI and the analytics panel are later work.
- Tasks behave like a **daily checklist**. Every task starts unticked each local day. Completion history is kept per day for future analytics.

## 2. Stack
| Area | Decision |
|---|---|
| Language | Python 3.11, standard library only, on the existing `uv` package scaffold (`src/todo_app`). |
| Storage | SQLite through plain `sqlite3`, no ORM. |
| Schema versioning | `PRAGMA user_version` plus numbered migrations that run on startup. |
| DB location | `$XDG_DATA_HOME/eww-todo/todo.db`, defaulting to `~/.local/share/eww-todo/todo.db`. The `EWW_TODO_DB` env var overrides it. |
| Install | `uv tool install --editable .` puts `todo` in `~/.local/bin`. |
| Tests | pytest as a uv dev dependency. |
| UI | Eww built from source with Wayland only (layer-shell). The config lives in the repo under `eww/`. |
| Old stack | The FastAPI, PostgreSQL and Alembic stack is retired and stays in git history only (`4b797e8`). |

## 3. Delivery phases
1. **Phase 1:** the CLI and storage. It's done when the CLI and all tests pass, before any Eww code is written.
2. **Phase 2:** Eww integration using `defpoll` and the CLI.
3. **Phase 3:** multiple lists, from both the CLI and the widget (section 10).
4. **Phase 4 (revised):** no socket daemon. A `todo watch` process feeds one Eww `deflisten` var, and a one-shot `todo state` handles instant refreshes after clicks. Tracked in `Discussions/COORDINATION_deflisten.md`.

## 4. Data model

### 4.1 Rules
- Tasks are independent of lists. Membership is many-to-many through `task_lists`.
- Completion is **not** stored on `tasks`. It lives only in `daily_tracking`, keyed by `(task_id, date)`.
- There are no timestamps and no counters. Analytics derive everything from `daily_tracking`.
- `date` is the **local** date from the system clock, as `YYYY-MM-DD`.
- Titles are unique across all tasks and case-insensitive (`COLLATE NOCASE`). They are trimmed, may not be empty, and are at most 200 characters.
- Ids are never reused (`AUTOINCREMENT`).
- Every foreign key is `ON DELETE CASCADE`. Every connection sets `PRAGMA foreign_keys = ON`.
- `position`, due date, priority, notes and tags are left out for now. Future migrations can add them.

### 4.2 Migration v1 (runs when `user_version = 0`, sets it to 1)
```sql
CREATE TABLE lists (
  id   INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL UNIQUE COLLATE NOCASE
);
CREATE TABLE tasks (
  id    INTEGER PRIMARY KEY AUTOINCREMENT,
  title TEXT NOT NULL UNIQUE COLLATE NOCASE
        CHECK (length(title) BETWEEN 1 AND 200)
);
CREATE TABLE task_lists (
  task_id INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
  list_id INTEGER NOT NULL REFERENCES lists(id) ON DELETE CASCADE,
  PRIMARY KEY (task_id, list_id)
);
CREATE INDEX task_lists_list ON task_lists(list_id);
CREATE TABLE daily_tracking (
  task_id INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
  date    TEXT    NOT NULL,
  is_done INTEGER NOT NULL DEFAULT 0 CHECK (is_done IN (0,1)),
  PRIMARY KEY (task_id, date)
);
CREATE INDEX daily_tracking_date ON daily_tracking(date);
CREATE TABLE list_activations (
  list_id INTEGER NOT NULL REFERENCES lists(id) ON DELETE CASCADE,
  date    TEXT    NOT NULL,
  PRIMARY KEY (list_id, date)
);
CREATE TABLE app_state (
  key   TEXT PRIMARY KEY,
  value TEXT NOT NULL
);
INSERT INTO lists (name) VALUES ('Inbox');
INSERT INTO app_state VALUES ('active_list_id', (SELECT id FROM lists WHERE name = 'Inbox'));
```
Migrations are an ordered list of SQL scripts in `db.py`. Each one runs in its own transaction together with its `user_version` bump.

Migration v2 (Phase 3, decision D16 in `Discussions/feature/multiple-list.md`) adds `daily_tracking.ticked_in INTEGER REFERENCES lists(id) ON DELETE SET NULL`, the list a tick was made in, and backfills it for existing done rows.

### 4.3 Concurrency
- `PRAGMA journal_mode = WAL` and `PRAGMA busy_timeout = 3000`.
- Every command runs in **one `BEGIN IMMEDIATE` transaction**, and that includes the activation step.

## 5. Daily tracking semantics
- **Activation:** activating list L for date D runs both of these in **one transaction**:
  1. `INSERT OR IGNORE INTO list_activations (L, D)`.
  2. `INSERT OR IGNORE INTO daily_tracking (task_id, D, 0)` for every task in L.

  A task in several activated lists is counted once, because of the `(task_id, date)` key.
- **Active list:** `app_state.active_list_id`. In Phase 1 it's always Inbox.
- **Every command** first activates the active list for today, which does nothing if that's already done, and then does its own work in the same transaction. `today` is read once per command and passed down.
- There's no timer or cron. A day's rows are created lazily, and their state at the end of the day is the day's final state. Days with no use have no rows.
- Only tasks in lists activated that day are tracked. A day's done count is rows with `is_done = 1`, and its undone count is rows with `is_done = 0`.
- **Adding a task** inserts the task, links it to the active list, and inserts a `(task, today, 0)` tracking row if that list is activated today.
- **Toggling** flips today's `is_done`. If there is no row for today, it refuses with `task N isn't in a list active today`.
- **Updating** a task that is done today is refused (the edit lock). The task must be unticked first.
- **Permanent delete** (`todo delete`) removes the task, its list links and all its tracking rows. Analytics recalculate from the rows that remain.
- A later "remove from list" command will keep the task and its tracking. Tasks in no list stay in the DB, hidden, until an "all tasks" view or a re-add exists.

## 6. CLI (`todo`)
| Command | Behaviour | Success output |
|---|---|---|
| `todo add "<title>"` | Validates, inserts, links to the active list, tracks for today. | `Added 4: Buy milk` |
| `todo update <id> "<title>"` | Validates and enforces uniqueness (a task may change its own title's case). Refused if done today. | `Updated 4: Buy oat milk` |
| `todo toggle <id>` | Flips today's state. | `Toggled 4: done` / `Toggled 4: not done` |
| `todo delete <id>` | Permanent delete, no confirmation. | `Deleted 4` |
| `todo list` | Tasks in the active list ordered by id, with today's state. | See below |
| `todo list --json` | Machine output for Eww. | `[{"id":1,"title":"Buy milk","done":false}]` |

Plain `todo list` output, with no colour (an empty list prints `No tasks.`):
```
 1  [ ] Buy milk
 2  [x] Call mom
12  [ ] Water plants
```
The Phase 1 CLI has no list commands and no `--list` flag.

**Errors:** messages go to stderr as `todo: error: <message>`.
- Exit `0`: success.
- Exit `1`: domain errors, which are an empty or too-long title, a duplicate title, an unknown id, the edit lock, and a task not tracked today.
- Exit `2`: usage errors (argparse).

Example messages:
- `task 7 not found`
- `a task titled "Buy milk" already exists`
- `task 3 is done; untick it before editing`
- `title cannot be empty`
- `title is longer than 200 characters`

## 7. Code layout (Phase 1)
```
pyproject.toml                  [project.scripts] todo = "todo_app.cli:main"; dev group: pytest
src/todo_app/__init__.py
src/todo_app/__main__.py        calls cli.main
src/todo_app/db.py              db_path(), connect(), migrate(), transaction() using BEGIN IMMEDIATE
src/todo_app/repository.py      Task dataclass, TodoError hierarchy, operations; no printing
src/todo_app/cli.py             argparse, output formatting, exception to exit-code mapping
tests/conftest.py               tmp DB via EWW_TODO_DB, fixed `today` values
tests/test_db.py
tests/test_repository.py
tests/test_cli.py
.gitignore                      .venv/, __pycache__/, .pytest_cache/
```
- `db.py` resolves the path (`EWW_TODO_DB`, then `$XDG_DATA_HOME`, then `~/.local/share`) and creates the parent dir. `connect()` opens with `isolation_level=None` for explicit transactions and sets `foreign_keys`, `busy_timeout` and `journal_mode`. It also runs the pending migrations.
- `repository.py`:
  - Operations: `activate_list(conn, list_id, today)`, `ensure_active_list_activated(conn, today)`, `get_active_list_id(conn)`, `add_task(conn, title, today)`, `update_task(conn, task_id, title, today)`, `toggle_task(conn, task_id, today)`, `delete_task(conn, task_id)`, `list_tasks(conn, today)`.
  - Exceptions: `TodoError` is the base, with `InvalidTitleError`, `DuplicateTitleError`, `TaskNotFoundError`, `TaskLockedError` and `NotTrackedTodayError`.
  - `today` is an explicit parameter so tests can simulate rolling over to a new day.
- `cli.py` computes `today = date.today().isoformat()` once, opens one transaction, calls `ensure_active_list_activated` and then the operation, and maps `TodoError` to exit 1.
- The code contains no comments or docstrings.

## 8. Phase 1 tests
- **db:**
  - A fresh DB migrates to `user_version = 1`.
  - Inbox and `active_list_id` are seeded.
  - Reopening is a no-op.
  - Foreign keys and WAL are on.
  - The `EWW_TODO_DB` and XDG path resolution works.
- **repository:**
  - Add, list, update, toggle, delete.
  - Trimming, empty titles, the 200-character limit, case-insensitive duplicates on add and update, and a self-rename that only changes case.
  - The edit lock.
  - Unknown ids.
  - IDs are never reused after deleting the highest id.
  - Daily reset: done on D, unticked on D+1, D's row is unchanged.
  - Activation is idempotent.
  - A task added mid-day gets a row.
  - Delete cascades to `task_lists` and `daily_tracking`.
  - Toggling a task linked to a list that isn't active refuses with `NotTrackedTodayError`.
- **cli (end-to-end via `python -m todo_app`):**
  - The `--json` shape.
  - The plain output and the `No tasks.` case.
  - Confirmation lines.
  - Exit codes 0, 1 and 2, with stderr messages.

**Phase 1 done when:** `uv run pytest` passes, and a manual `uv tool install --editable .` followed by `todo add/list/toggle/update/delete` behaves as specified.

## 9. Phase 2: Eww integration
- **Build Eww:**
  - Install the dependencies with `sudo dnf install rust cargo gtk3-devel gtk-layer-shell-devel glib2-devel pango-devel cairo-devel gdk-pixbuf2-devel libdbusmenu-gtk3-devel`.
  - Clone Eww to `~/src/eww` and check out the latest release tag.
  - Build with `cargo build --release --no-default-features --features=wayland`.
  - Copy the binary to `~/.local/bin/eww`.
- **Environment:** a single 1920×1080 `eDP-1` display at scale 1. Plasma panels sit on the top (32 px) and bottom (48 px). KWin supports `zwlr_layer_shell_v1` v5.
- **Window:**
  - Anchored to the top-right, 16 px from the right edge and 48 px from the top.
  - 360 px wide. The height grows with the content up to about 600 px, then scrolls.
  - `:stacking "bottom"`, `:exclusive false`, `:focusable "ondemand"`.
- **Data:**
  - Poll with `(defpoll tasks :interval "5s" "<todo> list --json")`.
  - Every action runs `eww update tasks="$(<todo> list --json)"` afterwards so the change shows immediately.
  - `<todo>` is the absolute path `~/.local/bin/todo`, set in one `defvar`.
- **Actions:**
  - Toggle with a checkbox per row. Done rows are greyed out.
  - Delete with a `×` per row, without confirmation.
  - Add with a text field at the top: Enter runs `todo add` and clears the field.
  - Rename stays in the CLI only. If the built Eww lacks `ondemand` focus, adding falls back to the CLI.
- **Files:** `eww/eww.yuck`, `eww/eww.scss` and `eww/launch.sh`. The script starts the daemon with `eww --config <repo>/eww daemon` and runs `open todo`.
- **Autostart:** `~/.config/autostart/eww-todo.desktop` runs `eww/launch.sh`.

## 10. Phase 3: Multiple lists, and later
- Phase 3 is list management, designed in `Discussions/feature/multiple-list.md` (D1–D15): create, rename, delete and switch lists; link tasks by adding an existing title; "remove from list" that deletes a task left in no list. It works from both the CLI and the widget. No "all tasks" view is needed. The run is tracked in `Discussions/COORDINATION_phase3.md`.
- Phase 4 (revised, branch `fix/deflisten`): the socket daemon was dropped as more than the app needs. `todo watch` checks `PRAGMA data_version` and the date about once a second and prints `{"tasks":[...],"lists":[...]}` only on change. Eww reads it with one `deflisten state` that replaces both defpolls. `action.sh` refreshes with `todo state`.
- Analytics (branch `feature/tracker-analytics`): a numbers-only stats tab in the widget and `todo stats`, built from `daily_tracking`, designed in `Discussions/feature/tracker_analytics.md` (T1–T16). The run is tracked in `Discussions/COORDINATION_analytics.md`.
- Later: charts and per-list analytics, and the visual design pass.

## 11. Decision log
The full question-by-question record (Q1–Q33) is in `continuation/grilling_session_info.md`. The follow-up session settled the rest:
- Q34: `list_activations`, with both inserts in one transaction.
- Q35: `app_state`.
- Q36–Q39: activation, mid-day tracking, toggle refusal and done-state display, all as recommended.
- Q40–Q44: list output, exit codes, confirmation lines, AUTOINCREMENT, WAL and busy timeout.
- Q45: migration v1 DDL.
- Q46–Q50: Eww build, placement, polling, widget actions, install and autostart.
