# Analytics tab in the widget (numbers only, v1)

## Context
Since day one the plan has listed "an analytics panel built from `daily_tracking` and `list_activations`" as later work (`Discussions/initial_plan.md:203`), but it was never designed. This plan was settled in a grilling session (decisions T1–T16 below). The result is a stats tab inside the existing widget that shows numbers only, with no charts, for two views: the last 7 days and the current calendar month.

## Decisions
- **T1 Scope.** The stats cover all lists together and come from `daily_tracking`. The `(task_id, date)` key makes each task-day count once. Per-list figures and `ticked_in` are not used in v1. Deleted tasks have no history, so they don't count, which is consistent with Q18.
- **T2 Today counts live.** Today's rows count in the 7-day and month numbers from the start of the day. The % rises as tasks are ticked.
- **T3 Streak grace.** An active day is a date with at least one row where `is_done = 1`.
  - The current streak is the run of consecutive active days ending today.
  - If nothing is ticked yet today, the streak ends yesterday instead. It only breaks once a day ends with no tick.
  - The best streak is the longest run of consecutive active days, all time.
  - Both streaks are the same whichever view is shown.
- **T4 Missing data breaks streaks.** A day with no rows breaks the streak, for example the widget was never opened or the active list was empty. So does a day with rows but no tick.
- **T5 Numbers shown:**
  - completion %, `done/tracked`, active days out of days so far in the range, and the current and best streaks;
  - one row per task with its own `done/tracked` and %;
  - "Perfect days" is left for later.
- **T6 Rounding.** The % is rounded down: `done * 100 // tracked`. It is `null` when `tracked = 0`, and the widget shows "—".
- **T7 Per-task rows.** Every task with at least one row in the range is listed, including tasks no longer in a list. The order is % descending, then title.
- **T8 Opening the tab.** A 📊 icon button sits at the right of the header and toggles `view` between `stats` and `tasks`. From the lists view it opens stats. While stats is open, the "N open" count is hidden.
- **T9 Default view.** The tab always opens on "7 days". The 📊 button sets `stats_range=week` whenever it opens the tab.
- **T10 CLI.** `todo stats [--range week|month] [--json]`.
- **T11 Build.** Sub-agents (`/use-subagents`) build it on branch `feature/tracker-analytics`, cut from `version_2`.
- **T12 Header title.** While stats is open, the header reads "Stats". Clicking it does nothing there.
- **T13 Layout**, from top to bottom:
  - the "7 days | Month" switch, with an active class on the selected button;
  - the range label;
  - a 2×2 grid of tiles, each a big value over a small caption:
    - completion %;
    - `done/tracked`;
    - active days, such as `5/7`;
    - streak, such as `3 · best 9`;
  - the per-task list;
  - "No data yet." when `tracked = 0`.
- **T14 Per-task list height.** The per-task list uses a `scroll` with the same sizing as the tasks list: at most 13 rows of 36px.
- **T15 CLI default.** `todo stats` defaults to `--range week`.
- **T16 Failures.** A stats error fails the whole `state` line, the same as any other error today. Stats are never silently left empty.

## Ranges
Ranges use local dates:
- `week` runs from `today-6` to `today`, and `days` is always 7;
- `month` runs from the first of the current month to `today`, and `days` is today's day of the month.

## Payload
A `stats` key is added to the watch/state payload. Both ranges are always sent, so switching views happens inside the widget with no process call:
```
"stats":{"streak":{"current":3,"best":9},
         "week":{"label":"Last 7 days","from":"2026-12-01","to":"2026-12-07","done":12,"tracked":20,"rate":60,"active_days":5,"days":7,
                 "tasks":[{"id":1,"title":"Read","done":7,"tracked":7,"rate":100}]},
         "month":{"label":"December 2026", ...same keys}}
```
- `todo watch` already re-emits when `data_version` or the date changes, so the stats stay live with no extra work.
- The existing `tasks` and `lists` keys stay byte-identical.

## Code
- **New module `src/todo_app/stats.py`.** It is read-only: no schema change, no migration, standard library only.
  - `range_stats(conn, start, end, today)` returns one range object.
  - `streaks(conn, today)` returns `{"current", "best"}`.
  - `stats_payload(conn, today)` returns `{"streak", "week", "month"}`.
- **`src/todo_app/cli.py`:**
  - `state_line` adds `"stats": stats_payload(conn, today)`.
  - A new `stats` subcommand runs `ensure_active_list_activated` inside `db.transaction`, as every command does.
  - Its plain-text output covers the range label, %, `done/tracked`, active days, the streaks, then one line per task.
  - `--json` prints the range object plus `"streak"`.
- **`eww/eww.yuck`:**
  - add `(defvar stats_range "week")`;
  - add the 📊 header button (T8, T9) and the "Stats" title (T12);
  - add a `stats-view` box (T13, T14) that reads `state.stats` with `jq`;
  - the `state` `:initial` value gains `"stats":{"streak":{"current":0,"best":0},"week":null,"month":null}`, and the view guards against `null`.
- **`eww/eww.scss`.** Styles for the switch, the tiles and the stat rows, in the existing look.
- **No comments** in any file.

## Sub-agent tasks
Coordination file: `Discussions/COORDINATION_analytics.md`.

| Task | Owner | Files owned | Depends on |
|---|---|---|---|
| A0 | main | the board, this file, `Discussions/initial_plan.md` (the "Later" line) | - |
| A1 | agent-core | new `src/todo_app/stats.py`, `src/todo_app/cli.py`, new `tests/test_stats.py`, `tests/test_cli.py`, `tests/test_watch.py` | A0 |
| A2 | agent-widget | `eww/eww.yuck`, `eww/eww.scss` | A1 (payload as above) |

**A1 tests** build data in a temp DB with explicit dates:
- **Streaks:**
  - a gap day breaks the run;
  - a day with rows but no tick breaks it;
  - today without a tick still keeps yesterday's run;
  - the best streak is computed across all history.
- **Ranges:**
  - the month bounds, including the 1st of the month;
  - the week bounds across a month boundary;
  - `days` values.
- **Rate:** rounded down, `null` when `tracked = 0`.
- **Per-task rows:** the ordering, and a task removed from its lists still appears.
- **CLI:** `todo stats` defaults to week, both text and `--json` output.
- **State:** `state` includes `stats`, and `tasks` and `lists` are unchanged.
- **Watch:** `watch` emits again after a tick.
- **Failure (T16):** a stats error makes `state` fail.

**A2** checks the widget with a scratch `EWW_TODO_DB`, a copy of `eww/` and a `--debug` daemon, as in earlier phases.
- It takes screenshots of the 7-day view, the month view and the empty state.
- It checks the log for parse errors and `Scope not in graph`.

## Verification
- `uv run pytest -q` passes in full: the current 364 tests plus the new ones.
- `todo stats` and `todo stats --range month --json` give sensible output on the real DB.
- In the live widget:
  - 📊 opens the tab on "7 days", and the header reads "Stats";
  - switching to "Month" is instant;
  - a tick in the tasks tab updates the numbers within about 1s;
  - the tasks and lists tabs behave as before.
