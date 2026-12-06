# Grilling Session — Eww To-Do Widget Foundation

Session date: 2026-12-05
Branch: `version_2`

## Goal

Plan the foundation of a to-do widget built on the Eww (Elkowar's Wacky Widgets) stack.

- The backend comes first, with minimal UI. Design work comes later.
- Future work includes managing multiple lists and an analytics panel for completed tasks. These are out of scope for now.
- The one exception: the storage design must support multiple lists from day one.

## Environment Facts (verified during session)

- **Repo:**
  - `src/todo_app/__init__.py` is an empty `uv init --package` scaffold.
  - `pyproject.toml` requires Python >=3.11, has no dependencies, and uses `uv_build`.
  - `.python-version` is 3.11.
  - `README.md` and `Discussions/initial_plan.md` are both empty.
- **Old version:** a FastAPI + PostgreSQL + SQLAlchemy + Alembic REST API with a single `todos(id, name, completed)` table. Its files are deleted in the working tree and still exist in commit `4b797e8`.
- **Desktop:** Fedora 44 running KDE Plasma 6.8 on Wayland (KWin with XWayland). The bar is Plasma's own panel. No waybar or Eww bar is running.
- **Eww:** not installed, and there is no `~/.config/eww`.
- **Tools:**
  - `uv` 0.13.1 is installed.
  - Python 3.11.17 is installed and managed by uv.
  - Python's `sqlite3` module works, with SQLite 3.51.2.
  - The `sqlite3` CLI is not installed.
  - `XDG_DATA_HOME` is not set.
- **Command name:** no `todo` command exists on PATH, so the name is free.

## Settled Decisions

### Stack and architecture
| # | Decision |
|---|----------|
| Q1 | Storage engine is **SQLite**. |
| Q5 | Plain `sqlite3`, no ORM. The schema version is tracked with `PRAGMA user_version`, and numbered migration steps run on startup. |
| Q6 | The database lives at `$XDG_DATA_HOME/eww-todo/todo.db`, which defaults to `~/.local/share/eww-todo/todo.db`. The `EWW_TODO_DB` env var overrides it. |
| Q9 | The old FastAPI/PostgreSQL/Alembic stack is fully retired and stays in git history only. |
| Q10 | Python 3.11, standard library only, on the existing uv scaffold. Installed with `uv tool install`. |
| Q12 | The CLI is a first-class interface. Phase 1 is done when the CLI and its tests pass, before any Eww code. |
| Q13 | Eww will be built from source: `cargo build --release --no-default-features --features=wayland` (layer-shell, which KWin supports). |
| Q14 | The widget is an **always-visible desktop widget**. |
| Q15 | The Eww config lives in the repo under `eww/` and is launched with `eww --config <repo>/eww`. |
| Q16 | The final plan will be written to `Discussions/initial_plan.md`. |
| Q23 | Code layout: `db.py` (connection, path, migrations), `repository.py` (operations, no printing) and `cli.py` (argument parsing and output). The future daemon reuses `repository.py`. |
| Q24 | The command is named **`todo`**: `todo add "<title>"`, `todo delete <id>`, `todo update <id> "<title>"`, `todo toggle <id>` and `todo list [--json]`. `--json` prints `[{"id":1,"title":"…","done":false}]`. Delete has no confirmation prompt. |
| Q25/Q33 | Tests use pytest as a uv dev dependency: unit tests on the repository/db layer plus a few CLI end-to-end tests. Each test uses a temporary database through `EWW_TODO_DB`. |

### Delivery phases (Q11)
1. **Phase 1:** CLI and storage with the basic features only. This is the current focus.
2. **Phase 2:** Eww integration using `defpoll`.
3. **Phase 3:** a daemon communicating over a Unix socket, with Eww using `deflisten` for immediate updates.

### Behaviour
| # | Decision |
|---|----------|
| Q7 | Phase 1 actions are **add, delete, update and toggle done**. Reordering and clear-completed are out of scope. |
| Q8 | Ticking a task greys out its title, and the title can't be edited while ticked. Unticking reverses this. |
| Q19 | Done tasks stay in place. Order is by `id`, which is insertion order. |
| Q20 | The edit lock is enforced in the backend: `todo update` on a done task exits non-zero with a clear message. |
| Q21/Q32 | Titles are trimmed, and empty titles are rejected. The maximum length is 200 characters. **No duplicate titles:** titles are unique across all tasks, case-insensitive (`COLLATE NOCASE`), for both add and update. |
| Q22 | The Phase 1 CLI exposes no list commands and no `--list` flag. Everything operates on "Inbox". |
| Q26 | Daily reset: every new day, all tasks start out **unticked** again. Tasks behave like a daily checklist. |
| Q27 | There is no midnight timer or cron. Today's tracking rows are created lazily and updated during the day, and a row's state at the end of the day is the day's final state. Days the machine was never used have no rows. **Only tasks from lists activated that day are tracked.** Switching lists adds that list's tasks to the same day's tracker, and a task in multiple activated lists is counted once. |
| Q28 | The daily tracker measures the completion status of **all tasks belonging to lists activated that day**, whether or not the user touched them. For a date, done = rows with `is_done = 1` and undone = rows with `is_done = 0`. |
| Q29 | The "day" is the **local** date from the system clock. |
| Q30 | In Phase 1, `todo delete <id>` is the **permanent delete**. "Remove from list" comes later with the list commands. |
| Q18 | A permanent delete removes the task, its list associations and its daily tracking records. Monthly analytics are recalculated from the remaining records. "Remove from list" keeps the task and its tracking data. |
| Q31 | Tasks that end up in no list keep existing in the database, with their tracking intact. They aren't shown until a later "all tasks" view or a re-add. |

### Storage model (Q2, Q3, Q4, Q17)
- Timestamps were dropped: no `created_at`, `completed_at` or `deleted_at` anywhere (Q3, Q4).
- No counters on task rows. Analytics derive done/undone totals from `daily_tracking` (Q17).
- `is_done` is not stored on `tasks`. Completion lives only in `daily_tracking`, keyed by `(task_id, date)`.
- Tasks are independent of lists. Membership is many-to-many through the `task_lists` junction table.
- `position`, due date, priority, notes and tags are left out of v1. They can be added through future migrations.

Current schema (`list_activations` and `app_state` were confirmed in Q34/Q35, and the full DDL is in Q45):

```
┌─────────────────────┐        ┌──────────────────────────────┐        ┌─────────────────────┐
│ tasks               │        │ task_lists  (junction)       │        │ lists               │
├─────────────────────┤        ├──────────────────────────────┤        ├─────────────────────┤
│ id     INTEGER PK   │◄───────│ task_id  FK → tasks.id       │        │ id    INTEGER PK    │
│ title  TEXT UNIQUE  │   1─*  │ list_id  FK → lists.id       │───────►│ name  TEXT UNIQUE   │
│        NOCASE       │        │ PK (task_id, list_id)        │  *─1   └─────────────────────┘
└─────────────────────┘        └──────────────────────────────┘          seeded: "Inbox"
          ▲                                                                      ▲
          │ 1─*                                                                  │ 1─*
┌─────────┴─────────────────────────────┐        ┌───────────────────────────────┴──────┐
│ daily_tracking                        │        │ list_activations   (Q34)             │
├───────────────────────────────────────┤        ├──────────────────────────────────────┤
│ task_id  FK → tasks.id                │        │ list_id  FK → lists.id               │
│ date     TEXT 'YYYY-MM-DD' (local)    │        │ date     TEXT 'YYYY-MM-DD' (local)   │
│ is_done  INTEGER 0/1                  │        │ PK (list_id, date)                   │
│ PK (task_id, date)                    │        └──────────────────────────────────────┘
└───────────────────────────────────────┘
                                                 ┌──────────────────────────────────────┐
                                                 │ app_state          (proposed, Q35)   │
                                                 ├──────────────────────────────────────┤
                                                 │ key    TEXT PK                       │
                                                 │ value  TEXT    e.g. active_list_id   │
                                                 └──────────────────────────────────────┘
```

- All foreign keys use `ON DELETE CASCADE`. Every connection sets `PRAGMA foreign_keys = ON`.
- The schema version is kept in `PRAGMA user_version`.

## Unanswered Questions (resume here)

**Q34 - Remembering which lists were activated today.**
Proposal: a `list_activations(list_id, date)` table, with `PK (list_id, date)` and `ON DELETE CASCADE`. Activating a list does two things:
- It inserts the `(list, today)` row.
- It runs `INSERT OR IGNORE` into `daily_tracking` for each of that list's tasks. The `(task_id, date)` key keeps a task in two activated lists counted once.

This also lets tasks added later to a list that was empty when activated be tracked, and gives analytics per-day list usage.
Recommended: Yes.

**Q35 - Which list is active right now.**
Options:
- (a) An `app_state(key TEXT PK, value TEXT)` table holding `active_list_id`.
- (b) A small file under `~/.local/state/eww-todo/`.

Phase 1 always uses Inbox, but the slot makes list switching later need no migration.
Recommended: (a), in the same database and the same transactions.

**Q36 - When activation happens in Phase 1.**
Every `todo` command first ensures the active list (Inbox) is activated for today, which is a no-op if it already is. So the first widget refresh after midnight starts the new day's tracker.
Recommended: Yes.

**Q37 - Tasks added or linked mid-day.**
A task added to a list already activated today gets a `daily_tracking` row for today right away, with `is_done = 0`. If its list isn't activated today, it gets no row until the list is activated.
Recommended: Yes.

**Q38 - Toggling a task with no row for today.**
This can happen later, for example toggling a task whose list wasn't activated today. Should the toggle refuse with an error or create the row on the spot? It can't happen in Phase 1.
Recommended: Refuse with a clear error ("task isn't in a list active today") to keep the "only activated lists are tracked" rule strict.

**Q39 - Showing done state on screen.**
`todo list` shows only the active list's tasks, each with today's `is_done` value. That value drives the grey-out and the Q20 edit lock.
Recommended: Yes.

### Branches still to explore after Q34–Q39
- Phase 1 migration v1 contents: the exact DDL and the seed rows ("Inbox", `active_list_id`).
- CLI output format of `todo list` without `--json` (readable table, done markers).
- Exit codes and error message conventions.
- Phase 2 details: `defpoll` interval, layer-shell placement and size of the always-visible desktop widget on KDE (which monitor and corner, the background layer), and how input/add works in the widget.
- Writing the agreed plan into `Discussions/initial_plan.md` (Q16).
