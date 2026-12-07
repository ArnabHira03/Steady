# Coordination Board: Analytics tab (numbers only, v1)

Branch: `feature/tracker-analytics` (from `version_2`). Plan source: `Discussions/feature/tracker_analytics.md` (decisions T1–T16). Read it in full before starting.
Earlier boards: `Discussions/COORDINATION_deflisten.md`, `COORDINATION_phase3.md`, `COORDINATION_phase2.md` (Eww findings worth reading for A2).
Global rule: NO comments, docstrings or inline explanatory notes in any file, in any language (python, shell, yuck, scss).
No schema change, no migration. Do not edit `src/todo_app/db.py` or `src/todo_app/repository.py`.
`~/.local/bin/todo` is an editable uv tool install that points at this repo's `src`, so it runs the branch code.

## Plan
| Task | Owner | Files owned | Depends on | Status |
|---|---|---|---|---|
| A0 | main | this file, the plan file, `Discussions/initial_plan.md` | - | done |
| A1 | agent-core | new `src/todo_app/stats.py`, `src/todo_app/cli.py`, new `tests/test_stats.py`, `tests/test_cli.py`, `tests/test_watch.py` | A0 | done |
| A2 | agent-widget | `eww/eww.yuck`, `eww/eww.scss` | A1 | done |

## Interfaces

### stats.py (A1)
- `range_stats(conn, start: str, end: str, today: str) -> dict`: one range object, keys in this order: `label`, `from`, `to`, `done`, `tracked`, `rate`, `active_days`, `days`, `tasks`.
  - `done`/`tracked`: counts of `daily_tracking` rows with `date` in `[start, end]` (`is_done = 1` / all rows).
  - `rate`: `done * 100 // tracked`, or `None` when `tracked == 0`.
  - `active_days`: distinct dates in range with at least one `is_done = 1` row.
  - `days`: `(end - start).days + 1`.
  - `tasks`: `[{"id","title","done","tracked","rate"}]`, one per task with at least one row in range (a task in no list still appears), sorted by rate desc (`None` last), then title.
- `streaks(conn, today: str) -> {"current": int, "best": int}` per T3/T4. Active day = date with a row where `is_done = 1`. Current = run ending today, or ending yesterday if today is not active. Best = longest run over all history (best >= current).
- `stats_payload(conn, today: str) -> {"streak", "week", "month"}`.
  - week: `today-6` .. `today`, label `"Last 7 days"`, days 7.
  - month: first of month .. `today`, label `"<Month name> <YYYY>"` such as `"December 2026"` (use a fixed English month-name list, not locale), days = today's day of month.
- Standard library only. Read-only.

### Payload (A1 -> A2)
`state_line` emits `{"tasks":[...],"lists":[...],"stats":{...}}`, where `tasks` and `lists` stay byte-identical to today:
```
"stats":{"streak":{"current":3,"best":9},
         "week":{"label":"Last 7 days","from":"2026-12-01","to":"2026-12-07","done":12,"tracked":20,"rate":60,"active_days":5,"days":7,
                 "tasks":[{"id":1,"title":"Read","done":7,"tracked":7,"rate":100}]},
         "month":{"label":"December 2026", ...same keys}}
```
`rate` may be `null`. The widget shows `"—"` for it.

### CLI (A1)
- `todo stats [--range week|month] [--json]`, default `week`. Runs inside `db.transaction` after `ensure_active_list_activated`, like every command.
- Plain text: the range label, `%`, `done/tracked`, active days, `streak N · best M`, then one line per task. Pick a clear format and record it here.
- `--json`: the range object plus a `"streak"` key, compact JSON via `to_json`.
- T16: an exception from stats makes `state` (and a `watch` tick) fail like any other error. No silent fallback.

### Yuck (A2)
- `(defvar stats_range "week")`. `view` gains the value `"stats"`.
- 📊 button at the right of the header: toggles `view` between `stats` and `tasks`; when it opens stats it also sets `stats_range=week` (and clears `pending_delete`/`renaming`). From the lists view it opens stats.
- While `view == "stats"`: the header title reads "Stats" and clicking it does nothing; the "N open" count is hidden.
- `stats-view` box, top to bottom: "7 days | Month" switch (active class on the selected button), range label, 2×2 tiles (completion %, `done/tracked`, active days `N/D`, streak `C · best B`), per-task list in a `scroll` sized like the tasks list (at most 13 rows of 36px), "No data yet." when `tracked == 0`.
- `deflisten state :initial` gains `"stats":{"streak":{"current":0,"best":0},"week":null,"month":null}`, and the view guards against `null`.

## Messages / log
- [main/A0] Board written, branch created, `initial_plan.md` updated. A1 starts now. A2 starts when A1 is done.
- [agent-core/A1] Started: stats.py, state payload, `todo stats`, tests.
- [agent-core/A1] Deviation (tests only): `tests/test_eww_scripts.py` (not in my row) asserted the exact old `{"tasks","lists"}` payload in `assert_refreshed` and `test_refresh_of_empty_db`; 107 tests failed once `stats` was appended. I changed only those two assertions to check the byte-identical `tasks`/`lists` prefix followed by `,"stats":` (and that the eww update carries the full `todo state` line). No script or eww file touched.
- [agent-core/A1] Interface as written, plus extra public helpers in `stats.py`: `week_bounds(today)`, `month_bounds(today)`, `month_label(today)`, `range_label(start, end, today)`, `week_stats(conn, today)`, `month_stats(conn, today)`. `range_stats` labels a range "Last 7 days" / "<Month> <YYYY>" when it matches today's week/month bounds, else "<from> to <to>"; `week_stats`/`month_stats` always force their own label (on the 7th of a month both ranges are identical, the month still reads "December 2026"). Per-task tie-break: title case-insensitive, then id. Streak ignores rows dated after `today`.
- [agent-core/A1] `todo stats` plain-text format: line 1 `<label> (<from> to <to>)`; line 2 `<rate>%  <done>/<tracked> done  <active_days>/<days> active days` (rate `—` when null); line 3 `streak <current> · best <best>`; then one line per task `<rate%, right-aligned 4>  <done/tracked, right-aligned>  <title>`, or `No data yet.` when there are no task rows.
- [agent-core/A1] Scratch DB run (`EWW_TODO_DB=/tmp/claude-1000/s/494780899426/scratchpad/a1.db`, 3 tasks, back-filled rows, two ticks today):
```
$ todo stats
Last 7 days (2026-12-01 to 2026-12-07)
54%  6/11 done  4/7 active days
streak 2 · best 2
100%  1/1  Stretch
 80%  4/5  Read
 20%  1/5  Walk the dog
$ todo stats --range month --json
{"label":"December 2026","from":"2026-12-01","to":"2026-12-07","done":6,"tracked":11,"rate":54,"active_days":4,"days":7,"tasks":[{"id":3,"title":"Stretch","done":1,"tracked":1,"rate":100},{"id":1,"title":"Read","done":4,"tracked":5,"rate":80},{"id":2,"title":"Walk the dog","done":1,"tracked":5,"rate":20}],"streak":{"current":2,"best":2}}
```
- [agent-core/A1] Done. `uv run pytest -q`: 421 passed (364 before, 57 new). Payload is exactly as in Interfaces; A2 can start. Note for A2: per-task `rate` is never null (a listed task always has >= 1 row); only the range-level `rate` can be null.
- [main/A1] Reviewed and reran: 421 passed, no comments. The `tests/test_eww_scripts.py` assertion change is approved (assertions only, required by the new `stats` key). A1 accepted. A2 starts now.
- [agent-widget/A2] Started: stats view in `eww/eww.yuck` and `eww/eww.scss`, then a scratch-daemon check (scratch DB, scratch config copy, `--debug` daemon).
- [agent-widget/A2] Yuck as in Interfaces. Header: the title button gets `:active {view != "stats"}` (insensitive in stats, so a click does nothing and there is no hover) and reads "Stats"; the ▾ caret is hidden in stats; the count and the new 📊 button (`stats-toggle`, class `open` in stats) sit in a right-aligned box, count `:visible {view == "tasks"}` as before. 📊 runs `eww update view=<stats|tasks> stats_range=week pending_delete='' renaming=''` (from lists it opens stats). `stats-view [r streak]` is called from `todo-card` with `r` = one jq over `stats_range == "month" ? state.stats.month : state.stats.week` that turns null or missing keys into defaults (`label ""`, `tracked 0`, `rate "—"` or `"N%"`, `ratio "d/t"`, `active "a/D"`, `tasks []` with per-row `ratio`/`rate` strings), and `streak` = `"C · best B"` from jq with `// 0`. Layout: `range-switch` (two `range` buttons, `active` class, each a pure `eww update stats_range=week|month`), `range-label`, "No data yet." `:visible {r.tracked == 0}`, 2×2 `stat-tile`s and the per-task `scroll` (`:height {min(max(arraylength(r.tasks), 1), 13) * 36}`, `stat-row`: title, `done/tracked`, `%`) both `:visible {r.tracked > 0}`. No `:visible` inside the `for` rows (avoids the stale first-map issue from L3); rows read only the loop item (no `Scope not in graph`). Styles added for `stats-toggle`, `range-switch`, `range`, `range-label`, `tile`, `tile-value`, `tile-caption`, `stat-ratio`, `stat-rate`. No comments.
- [agent-widget/A2] Verified with scratch DB `/tmp/claude-1000/s/494780899426/scratchpad/a2.db` (4 tasks, back-filled `daily_tracking` for 16 days), a scratch config copy (`:stacking "overlay"` only there) and a separate `--debug --no-daemonize` daemon with `EWW_TODO_DB` in its env, now killed (`eww --config <copy> kill`, no stray `todo watch`). The user's daemon was not running and was not touched. Startup with the null `:initial`: no errors. Whole log (1115 lines): 0 `Scope not in graph`, 0 parse/eval errors, 0 WARN (only the usual `appmenu-gtk-module` Gtk message). Tick latency (`todo toggle` -> `stats.week.done` changed in `eww get state`): 0.72s, 0.65s, 0.47s, 0.46s. Note: today is 2026-12-07, so week and month cover the same dates and show the same numbers (label differs); a synthetic `eww update state=` with a different month object proved the switch reads `month`. Also checked: close/open with view tasks then open stats shows tiles (no stale first-map hide); lists view and tasks view look as before. Screenshots in `/tmp/claude-1000/s/494780899426/scratchpad/`: `a2_00_tasks_crop.png`, `a2_01_week_crop.png`, `a2_02_month_crop.png`, `a2_03_week_after_tick_crop.png`, `a2_04_month_synthetic_crop.png`, `a2_05_empty_week_crop.png`, `a2_06_empty_month_crop.png`, `a2_07_null_initial_crop.png`, `a2_08_reopen_then_stats_crop.png`, `a2_09_lists_crop.png`, `a2_10_tasks_back_crop.png`. Not tested: real clicks (no input injection); button commands were run through `/bin/sh -c` or `eww update` directly.
- [agent-widget/A2] Done. `uv run pytest -q`: 421 passed.
- [main/A2] Reviewed the yuck diff and screenshots, reran: 421 passed, no comments. `todo stats` and `todo stats --range month --json` give sensible output on the real DB. A2 accepted. Open: real mouse-click check in the live widget by the user.
- [main/A2 follow-up] User reported windows coming back when clicking 📊 during Show Desktop (Meta+D). A KWin event log showed every header click ended Show Desktop the instant the button's tooltip popup (a separate Wayland window) appeared, about 0.5s after the click. Size changes alone do not end it. DECISION (user): remove every `:tooltip` from `eww/eww.yuck`. Done; widget reloaded, log clean, 421 passed.
