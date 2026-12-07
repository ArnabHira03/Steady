# Coordination Board: Phase 4 revised (deflisten watcher)

Branch: `fix/deflisten` (from `version_2`). Plan source: the user-approved plan that drops the socket daemon.
Earlier boards: `Discussions/COORDINATION.md`, `COORDINATION_phase2.md`, `COORDINATION_phase3.md` (Eww findings worth reading for W3).
Global rule: NO comments, docstrings or inline explanatory notes in any file, in any language (python, shell, yuck, scss).
No schema change. Do not edit `src/todo_app/db.py` or `src/todo_app/repository.py`.

## Plan
| Task | Owner | Files owned | Depends on | Status |
|---|---|---|---|---|
| W0 | main | this file, `Discussions/initial_plan.md` | - | done |
| W1 | agent-core | `src/todo_app/cli.py`, `tests/test_cli.py`, `tests/test_watch.py` (new) | W0 | done |
| W2 | agent-scripts | `eww/action.sh`, `tests/test_eww_scripts.py` | W1 | done |
| W3 | agent-widget | `eww/eww.yuck`, `eww/eww.scss` (only if needed) | W1 | done |

## Interfaces

### Payload
- One line, compact JSON (`separators=(",", ":")`, `ensure_ascii=False`): `{"tasks":[...],"lists":[...]}`.
- `tasks` items are exactly today's `todo list --json` items: `{"id":4,"title":"Exercise","done":false,"shared":true}`, in the same order.
- `lists` items are exactly today's `todo lists --json` items: `{"id":1,"name":"Inbox","active":true}`, in the same order.
- The existing `todo list --json` and `todo lists --json` outputs stay byte-identical. All four commands use shared builder helpers in `cli.py`.

### CLI (W1)
- `todo state`: prints the payload once. It runs like every command, inside `db.transaction` after `ensure_active_list_activated`. Exit 0, and errors follow the existing `todo: error: ...` with exit 1.
- `todo watch [--interval SECONDS]`, where the default is `1.0` and the value is a float > 0:
  - Opens one connection with `db.connect()`. It is autocommit (`isolation_level=None`), so it holds no transaction between ticks.
  - Each tick reads `PRAGMA data_version` and `date.today().isoformat()`.
  - On the first tick, or when either one changed since the last tick: inside `db.transaction`, run `ensure_active_list_activated(conn, today)`, then build the payload. Print it and flush stdout only if it differs from the last printed line.
  - The first tick always prints.
  - Its own activation write does not change its own `data_version`, so there is no feedback loop.
  - BrokenPipeError on stdout, KeyboardInterrupt or SIGTERM: exit 0 quietly, with no traceback. Close stdout safely so Python doesn't print the "Exception ignored" message.
  - A `TodoError` or `sqlite3.Error` during a tick prints `todo: error: <msg>` to stderr. The loop carries on, and that tick counts as unchanged so the next change retries.

### action.sh (W2)
- `refresh()` runs `"$TODO_BIN" state` once. On success it runs `"$EWW_BIN" --config "$DIR" update "state=$payload"`; an eww failure is ignored, as today. On failure it skips the update and returns the todo exit code.
- No other verb behaviour changes. The usage line is unchanged.

### Yuck (W3)
- `(deflisten state :initial "{\"tasks\":[],\"lists\":[]}" "<command running \"$HOME/.local/bin/todo\" watch>")`. Both defpolls are removed, including `:run-while`.
- Every former `tasks` read becomes `state.tasks`, and every `lists` read becomes `state.lists`. That includes the `jq(...)` calls, `arraylength`, both `for` loops and the header.
- Restart: check the eww source in `~/src/eww` to see whether `deflisten` restarts its script after it exits. If it does not, the command is `while :; do \"$HOME/.local/bin/todo\" watch; sleep 1; done`. Record the finding here.

## Messages / log
- [main/W0] Board written and `initial_plan.md` updated. W1 starts now; W2 and W3 start in parallel when W1 is done.
- [agent-core/W1] Started: shared payload builders, `todo state`, `todo watch` and tests.
- [agent-core/W1] Done: `todo state` and `todo watch [--interval S]` per the interface, no deviations. Shared helpers in `cli.py`: `today`, `task_items`, `list_items`, `to_json`, `state_line`, `read_state`, `watch_loop`. `list --json` and `lists --json` stay byte-identical. Invalid `--interval` (<= 0, nan, inf, non-numeric) exits 2. A tick error marks that data_version/date pair as seen, so it retries on the next change rather than every tick. A closed reader is only noticed on the next write, so a watch whose reader went away exits at the next change. Tests: 344 -> 364 (`tests/test_watch.py`), full suite green. Manual check: a line appeared within about 0.95s of starting `todo add x`, and SIGTERM gave exit 0 with empty stderr.
- [main/W1] Reviewed and reran: 364 passed, no comments. W1 accepted. W2 and W3 start now in parallel. W3 must also check that no orphan `todo watch` stays alive after `eww reload`, `eww kill` or `close todo`, because a watcher notices a closed reader only on its next write.
- [agent-widget/W3] Started: deflisten `state` in `eww/eww.yuck`, eww source check (restart and stop), live check in a scratch daemon.
- [agent-scripts/W2] Started: single `todo state` refresh in `eww/action.sh` updating one eww var `state`, and matching tests.
- [agent-scripts/W2] Done: `refresh()` runs `todo state` once; on success `eww --config $DIR update "state=$payload" || true` and returns 0, on failure skips the update and returns the todo exit code. Verbs, usage line and exit codes unchanged; actions still refresh after success or failure. No deviations. Tests: `assert_refreshed` now expects a single `state=<payload>` argument equal to `todo state` output and to `{"tasks":<list --json>,"lists":<lists --json>}`. Removed the 2 partial-refresh cases (no longer possible with one command); added `test_refresh_runs_todo_state_once` and `test_state_failure_skips_update_and_returns_todo_code`; rewrote the empty-DB, failing-TODO_BIN and lists-too tests. Tricky title and name tests also parse the payload and check values verbatim. test_eww_scripts.py 162 -> 162, full suite 364 passed. `bash -n` clean.
- [main/W2] Reviewed: accepted. One `todo state` call and one `state=` update. Waiting on W3.
- [agent-widget/W3] Eww source findings (`~/src/eww` at 48f5aa8, same as `~/.local/bin/eww` 0.6.0). (1) No restart: `ListenVarHandler::start` in `crates/eww/src/script_var_handler.rs` runs `sh -c <command>` once, and when `handle.wait()` fires the loop breaks and the task ends. The var stays in `listen_process_handles`, so nothing restarts it until the var is stopped and added again (reload, or close and open). A wrapper loop is needed. (2) Stopping: the child is spawned with `pre_exec(setpgid(0,0))`, so the shell leads its own process group. `terminate_handle` sends `killpg(pgid, SIGTERM)` to the whole group, waits up to 10s, then SIGKILLs only the shell. Callers: `App::load_config` (`eww reload` and the config file watcher) calls `stop_all()` and joins the handler thread; `App::close_window` calls `stop_for_variable` for globals no longer used; `App::stop_application` (`eww kill`) sends `StopAll` before `gtk::main_quit`. The wrapper shell, `todo watch` and a pending `sleep 1` all share the group, so they all get SIGTERM together. (3) `for x in {expr}`: `LoopWidgetUse::from_tail` (`crates/yuck/src/config/widget_use.rs`) takes any simplexpr via `expect_simplexpr`, so `(for task in {state.tasks} ...)` works. A bare `state.tasks` without braces would be read as one symbol, so the braces are required. (4) `ScopeGraph::update_value` does not compare old and new values, so every `UpdateVars` rebuilds both `for` loops. With deflisten, updates arrive only on a real change (or from `action.sh refresh`).
- [agent-widget/W3] DEVIATION from the Yuck interface: the command is `while kill -0 "$PPID" 2>/dev/null; do "$HOME/.local/bin/todo" watch; sleep 1; done` instead of `while :; ...`. Reason, seen live: with `while :`, a SIGKILLed or crashed daemon never sends the killpg. On the next DB change `todo watch` hits EPIPE and exits 0, and the loop then respawns a new `todo watch` every ~1s forever: each one prints its first line, gets EPIPE and exits. With the guard, the shell's `$PPID` (the daemon, fixed when the shell starts) is gone after a crash, so the loop ends after the next change. Normal stops are unaffected, because killpg takes down the whole group.
- [agent-widget/W3] Live check, using a scratch `EWW_TODO_DB`, a scratch config copy (`:stacking "overlay"` only there) and separate `--debug --no-daemonize` daemons, all now killed. The user's daemon was not running and was not touched. Renders tasks and lists. `todo add` from a terminal reached `eww get state` in 0.51s and 0.54s; `todo toggle` took 1.02s. A rename through the scratch `action.sh list-rename` showed up at once. Rename mode left idle 7s (twice): 0 `state` updates in the debug log, and the input is still there with its text. Restart: SIGKILL of `todo watch` brings a new one within 1s, and later adds still arrive. Orphan check (watcher procs: wrapper `sh` and `todo watch`): open 2 -> `eww reload` 2 (new pids, old group gone) -> file-watch reload 2 (new pids) -> `close todo` 0 -> reopen 2 -> `eww kill` 0, 0.3s later and on 3 more open/kill rounds. Daemon SIGKILL: wrapper and watcher survive until the next DB change, then both exit (with the guard). Logs: 0 `Scope not in graph`, 0 parse errors, 0 WARN. One ERROR `sending response from main thread: channel closed` came from an IPC `open` client during startup timing, not from the config. Screenshots: `/tmp/claude-1000/s/326376589837/scratchpad/w3_01_tasks_crop.png`, `w3_02_after_add_crop.png`, `w3_03_lists_crop.png`, `w3_04_rename_idle7s_crop.png`, `w3_05_renamed_crop.png`, `w3_06_rename_idle7s_guarded_crop.png`, `w3_07_tasks_guarded_crop.png` (all in that scratchpad).
- [agent-widget/W3] Done. `eww/eww.yuck`: both defpolls (and `:run-while`) are replaced by one `deflisten state`. Every `tasks`/`lists` read is now `state.tasks`/`state.lists`: header jq, count jq, both `arraylength` `:visible`s, both `:height`s, `(for task in {state.tasks})` and the lists-loop jq. `eww.scss` is unchanged and there are no comments. Open issues: (a) any real state change while renaming (e.g. a `todo add` from a terminal) rebuilds the lists loop, and typed rename text falls back to `rename_input` (the prefill). Before, `:run-while` froze `lists` while renaming. This is now rare (only on a real change), but not impossible. (b) Real clicks and typing were not tested, because there is no input injection tool. (c) Editing `eww/eww.yuck` live-reloads any daemon that uses the repo `eww/` config, and that daemon then starts the watcher.
- [main/integration] Reviewed W3: accepted, including the `kill -0 "$PPID"` guard deviation. Full suite 364 passed, and no comments in changed files. Known gap accepted: a real data change during a rename resets the rename text (rarer than before). The user daemon was not running and was left alone. Pending: user hand-test.
