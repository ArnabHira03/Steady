# Coordination Board: Phase 3 (Multiple lists)

Source spec: `Discussions/feature/multiple-list.md` (decisions D1 to D15 and the Defaults). Branch: `feature/multiple-lists` (from `version_2`).
Earlier boards: `Discussions/COORDINATION.md` (Phase 1), `Discussions/COORDINATION_phase2.md` (Phase 2, Eww findings).
Global rule: NO comments, docstrings or inline explanatory notes in any file, in any language (python, shell, yuck, scss).
No schema migration. Do not edit `src/todo_app/db.py`.

## Plan
| Task | Owner | Files owned | Depends on | Status |
|---|---|---|---|---|
| L0 | main | this file, `Discussions/initial_plan.md` | - | done |
| L1 | agent-core | `src/todo_app/repository.py`, `src/todo_app/cli.py`, `tests/test_repository.py`, `tests/test_cli.py` | L0 | done |
| L2 | agent-scripts | `eww/action.sh`, `tests/test_eww_scripts.py` | L1 | done |
| L3 | agent-widget | `eww/eww.yuck`, `eww/eww.scss` | L1, L2 interface | done |
| L4 | agent-tick | `src/todo_app/db.py`, `src/todo_app/repository.py`, `tests/test_db.py`, `tests/test_repository.py`, `tests/test_cli.py` | L1 | done |

## Interfaces

### Repository (L1)
- Inbox is the list with the smallest id (the seeded list, id 1). It is found by id, never by name, because it can be renamed.
- `@dataclass(frozen=True) class List: id: int; name: str; active: bool`
- `Task` gains `shared: bool` (task is in more than one list). Keep `id, title, done` first so existing positional use still works; give `shared` a default of `False`.
- New errors, all subclasses of `TodoError`: `InvalidListNameError`, `DuplicateListNameError`, `ListNotFoundError`, `ProtectedListError`, `TaskNotInListError`, `AlreadyInListError`.
- `MAX_LIST_NAME_LENGTH = 40`. Names are stripped; empty or longer than 40 raises `InvalidListNameError`; equal ignoring case to another list raises `DuplicateListNameError`. Renaming a list to its own name with a different case is allowed.
- `list_lists(conn) -> list[List]` ordered by id.
- `resolve_list(conn, ref: str) -> List`: exact name ignoring case first, then a numeric id; else `ListNotFoundError`.
- `create_list(conn, name, today) -> List`: creates and switches to it (via `switch_list`).
- `rename_list(conn, list_id, name) -> List`.
- `delete_list(conn, list_id, today) -> tuple[List, int]`: the deleted list and the count of tasks deleted (tasks in no list afterwards, D7). Inbox raises `ProtectedListError`. If it was active, switch to Inbox first (D6 cleanup on the deleted list is moot since it is deleted; Inbox gets activated for today).
- `switch_list(conn, list_id, today) -> List`: no-op if already active. Otherwise `_deactivate_if_untouched(conn, old_id, today)` (D6/D13), set `app_state.active_list_id`, `activate_list(conn, new_id, today)`.
- `_deactivate_if_untouched(conn, list_id, today)`: if no task of the list has `is_done = 1` today, delete the list's `list_activations` row for today and delete today's `daily_tracking` rows of its tasks, except tasks that are also in another list that has a `list_activations` row for today.
- `remove_task(conn, task_id, today) -> tuple[Task, bool]`: unlinks from the active list; returns the task and `deleted` (True when it was in no other list and was deleted with its history, D9). Unknown id -> `TaskNotFoundError`; not in the active list -> `TaskNotInListError`. When the task survives, its tracking rows are left alone.
- `add_or_link_task(conn, title, today) -> tuple[Task, bool]`: returns the task and `linked`. `add_task(conn, title, today) -> Task` keeps its signature and returns `add_or_link_task(...)[0]`, so existing callers and tests stay valid. If a task with that title exists (ignoring case): already in the active list -> `AlreadyInListError`; else link it to the active list and, if the active list is activated today, `INSERT OR IGNORE` today's tracking row (one shared tick). The returned task keeps the stored title.
- `list_tasks` fills `shared`.
- The orphan cleanup shared by D7 and D9 is one helper that deletes tasks with no `task_lists` row and returns how many it deleted.

### Tick credit (L4, decision D16)
- A tick counts only for the list it was made in. Case 1: tick a task shared by A and B while in A, B never opened: B is not tracked (already true). Case 2: B opened and untouched, the shared task ticked in A: switching away from B un-tracks B.
- Migration v2 appended to `MIGRATIONS` in `db.py`: `ALTER TABLE daily_tracking ADD COLUMN ticked_in INTEGER REFERENCES lists(id) ON DELETE SET NULL`, then backfill rows with `is_done = 1` to the smallest id among the task's lists activated on that row's date (NULL if none). Fresh DBs end at `user_version` 2.
- `toggle_task`: ticking done sets `ticked_in = get_active_list_id(conn)`; unticking sets NULL.
- `_deactivate_if_untouched`: touched = a row with `date = today`, `is_done = 1`, `ticked_in = list_id`, whose task is still in that list (`task_lists` row for `(task_id, ticked_in)`). The rest of the cleanup is unchanged.
- No change to CLI output, `list --json`, action.sh or the widget.
- [main] Gap 1 resolved: the D6 cleanup in `_deactivate_if_untouched` deletes only today's `is_done = 0` rows of the list's tasks (with the existing exception for tasks in another list activated today). A done row is never deleted by cleanup, because it is a tick credited elsewhere (or to a list the task has since left).
- [main] Gap 2 resolved: on ticking, `ticked_in` is the active list if the task is in it; otherwise the smallest id among the task's lists activated today (the task must have a tracking row today, so one exists or the toggle already fails).
- [main] Accepted: `delete_list` also sets `ticked_in = NULL` explicitly for the deleted list.

### CLI (L1)
Every command still runs inside one `db.transaction` after `ensure_active_list_activated`. Errors print `todo: error: <msg>` to stderr and exit 1.
| Command | stdout |
|---|---|
| `todo add <title>` | `Added 4: Exercise`, or `Linked 4: Exercise` when it linked an existing task |
| `todo remove <id>` | `Removed 4: Exercise` or `Deleted 4: Exercise` |
| `todo switch <list>` | `Switched to Workday` (also when already active) |
| `todo lists` | one line per list: `* 1  Inbox` for the active one, `  2  Workday` otherwise; ids right-aligned to the widest id |
| `todo lists --json` | `[{"id":1,"name":"Inbox","active":true}]` compact, `ensure_ascii=False` |
| `todo lists new <name>` | `Created list 2: Workday` |
| `todo lists rename <list> <name>` | `Renamed list 2: Office` |
| `todo lists delete <list>` | `Deleted list 2: Office (3 tasks deleted)`; `(1 task deleted)` for one |
| `todo list --json` | `[{"id":4,"title":"Exercise","done":false,"shared":true}]` |
- `<list>` arguments go through `resolve_list`. Names and titles must accept leading dashes after `--` (`todo lists new -- "-x"`, `todo lists rename 2 -- "-x"`).
- `todo lists` with no subcommand lists. `--json` belongs to the bare `todo lists` form.

### `eww/action.sh` (L2)
Existing verbs unchanged (`add [title]`, `toggle <id>`, `delete <id>`, `refresh`). New:
- `remove <id>` -> `"$TODO_BIN" remove <id>`
- `switch <id>` -> `"$TODO_BIN" switch <id>`
- `list-delete <id>` -> `"$TODO_BIN" lists delete <id>`
- `list-new [name]` -> name from `$2` or stdin (same rules as `add`) -> `"$TODO_BIN" lists new -- "$name"`
- `list-rename <id> [name]` -> name from `$3` or stdin -> `"$TODO_BIN" lists rename <id> -- "$name"`
- Ids must match `^[0-9]+$` (exit 2 otherwise, no refresh).
- `refresh` now updates both `tasks` (from `todo list --json`) and `lists` (from `todo lists --json`). Every verb ends with this refresh, success or failure. Exit codes as in Phase 2.
  - [L2] Refresh is ONE call: `"$EWW_BIN" --config "$DIR" update "tasks=<json>" "lists=<json>"` (tasks first). Eww source at `48f5aa8` confirms it: `Update { mappings: Vec<(VarName, DynVal)> }` in `crates/eww/src/opts.rs`, each arg split on the first `=`, and `DaemonCommand::UpdateVars` applies them in a loop.
  - [L2] If one `--json` call fails, the other var is still updated (one `update` call with only that pair); if both fail, no `eww update` runs. `action.sh refresh` exits with the exit code of the first failing `--json` call; other verbs keep the todo operation's exit code. A failing `eww update` never changes the exit code.
  - [L2] `list-new`/`list-rename` name: `$2`/`$3` if given, else all of stdin with trailing newlines stripped, as `add`. Extra args, a missing id, or an id not matching `^[0-9]+$` exit 2 with the usage line and no refresh. `list-rename <id>` with no name reads stdin. todo stdout is discarded; stderr passes through.
  - [L2] Caveat for L3: `todo switch/lists rename/lists delete` resolve by exact name first, then id, so `action.sh switch 3` targets a list NAMED "3" if one exists (verified). Not fixable in action.sh without touching L1.

### Yuck (L3)
- `defpoll lists` every `5s` of `"$HOME/.local/bin/todo" lists --json 2>/dev/null || echo '[]'`, `:initial "[]"`.
- Vars: `view` (`"tasks"` or `"lists"`), `pending_delete` (`""` or `"task:<id>"` / `"list:<id>"`), `renaming` (`""` or list id), `rename_input`, `list_input`.
- All commands go through `${EWW_CONFIG_DIR}/action.sh` with `:timeout "5s"`; user-typed text goes through a quoted heredoc on stdin, as in Phase 2.

## Messages / log
- [main/L0] Board written. L1 starts now; L2 and L3 start in parallel when L1 is done.
- [agent-core/L1] Started. `db.connect` sets `PRAGMA foreign_keys = ON`; `delete_list` and the orphan helper still delete `task_lists`, `list_activations` and `daily_tracking` rows explicitly, so they hold with foreign keys off too (tested).
- [agent-core/L1] Done. All board interfaces implemented as written, no interface changes. Error messages chosen (the board did not fix them): `list name cannot be empty`, `list name is longer than 40 characters`, `a list named "X" already exists`, `list 7 not found` (numeric ref or id), `list "X" not found` (name ref), `list "X" is the inbox and cannot be deleted`, `task 4 is not in list "Inbox"`, `a task titled "X" is already in this list`. `AlreadyInListError` subclasses `TodoError` directly, so `todo add` of a title already in the active list now prints that message instead of the old `already exists` one (3 existing tests updated). `delete_list` returns the list as it was before deletion (`active` true if it was the active one). `todo lists --json new X` is accepted by argparse (harmless). `uv run pytest -q`: 222 passed (136 existing, 86 new). Manual temp-DB run checked D6 rows (untouched Inbox lost its activation and tracking rows, shared task linked to activated Workday kept its row). L2/L3 can start.
- [main/L1] Reviewed and reran: 222 passed. L1 accepted, including the D8 change that a title already in the active list now raises `AlreadyInListError`. Known quirk accepted: `todo lists --json new X` ignores `--json`. L2 and L3 start now in parallel.
- [agent-scripts/L2] Done. `eww/action.sh`: verbs `remove`, `switch`, `list-delete`, `list-new`, `list-rename` added as in the L2 interface, usage line updated, refresh updates `tasks` and `lists` in one `eww update` call (details in the L2 sub-bullets). `tests/test_eww_scripts.py`: `assert_refreshed` now expects both pairs; new tests for each verb's success and failure paths, TRICKY_TITLES as list names via argv and stdin, 40/41-char names, sh heredoc, `list-new` switching, partial refresh, and existing verbs refreshing `lists`. File: 161 tests. `uv run pytest -q`: 320 passed. `bash -n` ok; shellcheck not installed. Open issue for main: numeric list names shadow ids in `resolve_list` (see L2 caveat).
- [agent-widget/L3] Started. Yuck/scss written. Interface addition: `defpoll lists` has `:run-while {renaming == ""}`, because a poll rewrites `lists` every 5s even when unchanged, which rebuilds the `for` rows and would wipe the inline rename input while typing (source: `script_var_handler.rs` sends every poll result, `build_widget.rs` rebuilds loop children on every update). The ✎ click prefills `rename_input` from the name through a quoted heredoc. Note: the user's running daemon uses `eww/` as its config, so it live-reloads these files.
- [main/L2] Reviewed L2: accepted. FIX for the all-digit list name issue L2 raised: `resolve_list(conn, ref, by_id=False)`; `todo switch`, `lists rename`, `lists delete` take `--id` (reference resolved by id only, non-numeric -> `ListNotFoundError`). `action.sh` now calls `switch --id`, `lists rename --id`, `lists delete --id`, so widget ids are never read as names. Tests added in `test_cli.py` and `test_eww_scripts.py`. Full suite: 323 passed. L3: no change needed on your side; keep passing ids to action.sh.
- [agent-widget/L3] Eww findings while building: (1) a widget that references a global var (here `lists[0].id`) inside a `for` body over that same var logs `Scope not in graph` on every update, because the loop drops its child scopes before the var's other listeners run. Fix: the loop iterates `jq(lists, '. as $all | [.[] | . + {inbox: (.id == $all[0].id)}]')` and the × uses `:visible {!item.inbox}`. (2) `:visible` is unreliable for a widget that is hidden when first built and later shown: `connect_first_map` re-applies the stale initial value on the first map and hides it again. The name button and the rename input therefore share a `stack` with `:selected {renaming == item.id ? 1 : 0}` instead of two `:visible`s.
- [agent-widget/L3] Done. Header: the active list name (jq over `lists`, falls back to "To-do", `limit-width 24`) plus ▾/▴ in a button that toggles `view` and clears `pending_delete` and `renaming`; the open count shows only in tasks view. Task ×: `if ${task.shared} || [ '${pending_delete}' = 'task:<id>' ]; then action.sh remove <id>; eww update pending_delete=''; else eww update pending_delete='task:<id>'; fi`, label "Delete?" when pending. Toggle and add also clear `pending_delete`. Lists panel: rows in id order (name, ✎, ×; × hidden for the first entry), active row class `active`, pending row class `pending`. Name click: `action.sh switch <id> && eww update view=tasks ...`. ✎ prefills `rename_input` from the name via a quoted heredoc inside `$(...)` and sets `renaming`; ✎ again cancels. Rename Enter: `action.sh list-rename <id>` heredoc `&& eww update renaming='' rename_input='' pending_delete=''`. List ×: two clicks via `list:<id>`, panel stays open. "New list" input: `action.sh list-new` heredoc `&& eww update list_input='' view=tasks pending_delete='' renaming=''`; a refused name stays in the field. Delimiters: `EWW_TODO_LIST_NEW_B62E1D`, `EWW_TODO_LIST_RENAME_4D8E2B`, `EWW_TODO_LIST_NAME_9C1F5A`.
- [agent-widget/L3] Verified with a scratch `EWW_TODO_DB`, a scratch copy of `eww/` (`:stacking "overlay"` only there) and a separate `--debug` daemon, now killed. Each command string was taken from the yuck, interpolated and run through `/bin/sh -c`: rename to `Don't "x" $HOME` (stored verbatim), ✎ prefill of that name arrives verbatim in `rename_input`, ✎ cancel, list-new `Side "q" $(id) ;`x`` (created, switched, view back to tasks, input cleared), duplicate `INBOX` refused (rc 1, text kept, panel stays), header toggle both ways, switch, toggle, unshared × first click (`task:1`, "Delete?") then second click (task deleted), shared × acts at once (unlinked, still in the other list), list × two clicks, Inbox has no ×. The `lists` poll stops while renaming and restarts after (daemon log). No parse errors and no `Scope not in graph` after the jq fix. Screenshots in the session scratchpad: `01_tasks_crop.png`, `02_lists_crop.png`, `03_rename_crop.png`, `03_rename_tricky_crop.png`, `04_list_delete_crop.png`, `05_task_delete_crop.png`. Not tested: real clicks and typing. The user's running daemon (config `eww/`) did not pick up the new yuck (`eww get view` says not found); it needs `eww --config eww reload` or a relaunch.
- [main/integration] Reviewed L3 yuck/scss and screenshots; accepted, including the `:run-while {renaming == ""}` addition on the `lists` poll. No comments in any changed file. Full suite 323 passed. Reloaded the user's eww daemon onto the new config. Pending: user hand-test of real clicks and typing in the lists panel.
- [main/L4] DECISION (user): D16, a tick credits only the list it was made in (interface above). L4 starts.
- [main/L4] L4 planned only (believed plan mode was on). Plan accepted; gaps 1 and 2 resolved in the L4 interface. Go.
- [agent-tick/L4] Started from the board contract; gaps 1 and 2 implemented as resolved by main.
- [agent-tick/L4] Done. `db.py`: migration v2 appended (v1 text unchanged): `ALTER TABLE daily_tracking ADD COLUMN ticked_in INTEGER REFERENCES lists(id) ON DELETE SET NULL` (accepted by SQLite 3.51.2 with foreign keys on, NULL default) plus the backfill. `repository.py`: `toggle_task` sets `ticked_in` via `_credit_list` (active list if the task is in it, else MIN of the task's lists activated today, NULL if none) and clears it on untick; `_deactivate_if_untouched` uses the D16 touched rule and deletes only `is_done = 0` rows; `delete_list` sets `ticked_in = NULL` explicitly. CLI output and JSON unchanged. Tests: `test_db.py` version 1 -> 2 (pending-migration test 2 -> 3), column/FK check, v1 DB upgrade with backfill across 3 lists and 2 dates, empty v1 upgrade; `test_repository.py` 17 D16 tests (Case 1, Case 2 both orders, Case 2b, untick/re-tick from B, remove from A, done row survives cleanup, not-done rows still cleaned, toggle outside active list incl. smallest activated id and no activated list, delete credited list with FK on/off); `test_cli.py` one Case 2 test. `uv run pytest -q`: 344 passed. Manual temp-DB run: Case 1 -> activations [(1)], tracking [(1,1,1)]; Case 2 open Workday then back -> Workday activation removed, done row kept; tick in Workday -> Workday stays tracked, ticked_in 2. No comments in any changed file.
- [main/integration] Reviewed L4: accepted. Full suite 344 passed. Design doc D13/D16 updated.
