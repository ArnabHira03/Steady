# Phase 3: Multiple lists

## Context
The schema already supports multiple lists (`lists`, `task_lists`, `list_activations`, `app_state.active_list_id` in `src/todo_app/db.py` migration v1), but only Inbox exists and nothing can change the active list. This phase lets the user create, rename, delete and switch lists, and move tasks between them, from both the CLI and the Eww widget. The Unix-socket daemon moves to Phase 4. One small schema migration (v2) was added later for D16: `daily_tracking.ticked_in`, the list a tick was made in.

## Decisions (from grilling)
- D1 A list is a separate checklist. One list, the active list, is shown at a time.
- D2 Lists are Phase 3. The daemon is Phase 4.
- D3 Everything works in both the CLI and the widget.
- D4 List names: trimmed, 1 to 40 characters, unique ignoring case.
- D5 Inbox can be renamed, never deleted.
- D6 Switching away from a list that has no task ticked today (D13) removes that list's activation for today and its tracking rows for today, except rows of tasks that are also in another list activated today. A list with a tick today stays in today's stats.
- D7 Deleting a list deletes the tasks that were only in that list, with their history. Tasks in other lists stay.
- D8 Adding a title that already exists links that task to the active list (one shared tick per day). If it is already in the active list, the add is refused.
- D9 Removing a task from a list deletes it with its history if it is then in no list. `todo delete` still deletes it everywhere. So no task ever exists outside a list, and no "All tasks" view is needed.
- D10 The CLI uses a `todo lists` group (below).
- D11 Clicking the list name in the widget header swaps the task view for a lists panel.
- D12 The widget asks for a second click before deleting a list. The CLI deletes at once and reports the count of deleted tasks.
- D13 "Touched today" means at least one task was ticked done today while this list was active, is still ticked, and is still in the list (D16).
- D14 The widget task × acts at once when the task is in another list too. It asks for a second click ("Delete?") when removing it would delete it.
- D15 Lists-panel rows show the name only, with the active list highlighted.
- D16 (follow-up) A tick counts only for the list it was made in. The done state is still one shared tick per task per day (D8), so a shared task shows ticked in every list.
  - Case 1: ticking a task shared by A and B while in A does not track B if B was never opened that day.
  - Case 2: if B was opened but nothing was ticked in B, a shared task ticked in A does not keep B tracked; switching away from B un-tracks it.
  - Unticking clears the credit; ticking again credits the list it is ticked in.
  - Switching away from an untouched list never deletes a done row, since that tick belongs to another list.
  - Ticking a task that is not in the active list credits the smallest-id list holding it that is activated today.

## Defaults (assumed, not discussed)
- Lists are ordered by id, so Inbox is first and the rest follow creation order.
- Deleting the active list switches to Inbox (activating Inbox for today).
- `<list>` arguments match an exact name (ignoring case) first, then a numeric id.
- `todo lists new` switches to the new list. In the widget panel, switching or creating a list closes the panel.
- `todo remove <id>` errors if the task is not in the active list. Renaming a task to a title used elsewhere stays refused.
- Switching to the already-active list does nothing.

## CLI
| Command | Effect | Output |
|---|---|---|
| `todo lists` | All lists, active one marked | `* 1  Inbox` / `  2  Workday` |
| `todo lists --json` | Widget feed | `[{"id":1,"name":"Inbox","active":true}]` |
| `todo lists new <name>` | Create and switch | `Created list 2: Workday` |
| `todo lists rename <list> <name>` | Rename | `Renamed list 2: Office` |
| `todo lists delete <list>` | Delete (D7). Refused for Inbox | `Deleted list 2: Office (3 tasks deleted)` |
| `todo switch <list>` | D6 on the old list, set `active_list_id`, activate the new one | `Switched to Workday` |
| `todo remove <id>` | Unlink from the active list, D9 | `Removed 4: Exercise` or `Deleted 4: Exercise` |
| `todo add <title>` | Now links an existing title (D8) | `Linked 4: Exercise` when linking |

`todo list --json` gains an additive field `"shared": true|false` (task is in more than one list), which D14 needs.

## Implementation
1. **`src/todo_app/repository.py`**
   - New: `List` dataclass and errors `InvalidListNameError`, `DuplicateListNameError`, `ListNotFoundError`, `ProtectedListError`, `TaskNotInListError`, `AlreadyInListError`, all subclasses of `TodoError`.
   - New functions: `list_lists`, `resolve_list`, `create_list`, `rename_list`, `delete_list`, `switch_list`, `remove_task`.
   - Changed: `add_task` links an existing title, and `list_tasks` returns `shared`.
   - Reuse `activate_list`, `_is_activated`, `_clean_title`-style validation and `_check_unique`.
   - D6 cleanup lives in one helper, `_deactivate_if_untouched(conn, list_id, today)`, called by `switch_list` and by `delete_list` when the active list is deleted.
   - D7 and D9 share a helper that deletes tasks left with no `task_lists` row.
2. **`src/todo_app/cli.py`**: add the `lists` subparser group plus `switch` and `remove`. Map the new errors to exit 1 through the existing `TodoError` handling. One transaction per command, as now.
3. **`eww/action.sh`**: new verbs `remove <id>`, `switch <id>`, `list-new` (name from stdin, same heredoc pattern as `add`), `list-rename <id>` (name from stdin), and `list-delete <id>`. After every verb, refresh both `tasks` and `lists`.
4. **`eww/eww.yuck`** and **`eww/eww.scss`**:
   - Add a `lists` poll and the vars `view` (tasks or lists), `pending_delete` (a task or list id waiting for its second click), `renaming` and `rename_input`.
   - The header shows the active list name as a button that toggles `view`.
   - The lists panel has one row per list (name; ✎ for an inline rename input; × with the "Delete?" second click, hidden for Inbox) and an input to add a new list.
   - The task × uses `task.shared` to choose between acting at once and the second-click confirm.
5. **Tests**
   - `tests/test_repository.py` and `tests/test_cli.py`: every decision D4 to D14 and every default above. That includes the D6 shared-task case, deleting the active list falling back to Inbox, and refusing to delete Inbox.
   - `tests/test_eww_scripts.py`: the new action verbs, with fake eww asserting that both `tasks` and `lists` are refreshed.
6. **Docs**
   - Update `Discussions/initial_plan.md` section 10 (Phase 3 is lists, Phase 4 is the daemon).
   - Add a `Discussions/COORDINATION_phase3.md` board for the subagent run.
   - Work happens on a branch `feature/multiple-lists` off `version_2`.
   - No code comments, per CLAUDE.md.

Suggested split for /use-subagents: L1 repository and CLI with tests; then L2 action.sh with tests and L3 widget yuck/scss, in parallel once the L1 interfaces (CLI output and JSON shapes above) are fixed.

## Verification
- `uv run pytest` passes (136 existing tests plus the new ones).
- Manual CLI run against a temp DB (`EWW_TODO_DB=...`):
  - create Workday;
  - add a task and tick it;
  - switch to a new list and back, then check `list_activations` and `daily_tracking` rows against D6;
  - delete a list and confirm only its own tasks are gone.
- Widget: reload eww with `eww/launch.sh`.
  - Use the header to open the panel, then create, rename, switch and delete lists (each delete needs a second click).
  - Use × on a shared task (acts at once) and on an unshared task (asks first).
  - Take a spectacle screenshot of each state.
