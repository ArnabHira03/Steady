# Coordination Board: Phase 2 (Eww Integration)

Source spec: `Discussions/initial_plan.md` section 9. Branch: `feature/eww-integration` (from `version_2`).
Phase 1 board: `Discussions/COORDINATION.md`. Do not edit `src/todo_app/*` or existing tests.
Global rule: NO comments, docstrings or inline explanatory notes in any file, in any language (yuck, scss, shell, python, desktop files).

## Plan
| Task | Owner | Files owned | Depends on | Status |
|---|---|---|---|---|
| E0 | main | this file, Eww source checkout `~/src/eww` | - | done |
| E1 | agent-scripts | `eww/action.sh`, `eww/launch.sh`, `eww/install-autostart.sh`, `tests/test_eww_scripts.py` | E0 | done |
| E2 | main | `~/src/eww` build, `~/.local/bin/eww` | user installs build deps (sudo) | done |
| E3 | agent-widget | `eww/eww.yuck`, `eww/eww.scss` | E1 interface, E2 binary | done |

## Findings from the Eww source (main/E0)
- Commands from widgets run as `/bin/sh -c <cmd>` with the daemon's environment.
- `{}` in `onaccept`/`onchange` is replaced with the raw text, no escaping. A title like `Don't forget` breaks naive quoting. Pass titles through a quoted heredoc to `action.sh add` on stdin.
- Widget commands have a default `:timeout "200ms"` after which the child is killed. Every action must set an explicit `:timeout` (use `"5s"`).
- `checkbox` re-runs its `onchecked`/`onunchecked` when `:checked` changes from a poll (the old handler is still connected during `set_active`). Do not use `checkbox`; use a `button` with a glyph.
- v0.6.0 `:focusable` is bool only. `"ondemand"` exists only on `master` (commit `2c81b3f`, Dec 2024). The version to build is decided by the user (see log).
- Eww exposes `EWW_CONFIG_DIR` as a magic variable inside yuck.

## Interfaces

### `eww/action.sh` (E1), bash, executable
- `action.sh add [title]`: title is `$2` if given, else all of stdin with trailing newlines stripped. Runs `"$TODO_BIN" add -- "$title"`.
- `action.sh toggle <id>` -> `"$TODO_BIN" toggle <id>`; `action.sh delete <id>` -> `"$TODO_BIN" delete <id>`; `action.sh refresh` -> refresh only.
- After the operation (success or failure) it refreshes: `"$EWW_BIN" --config "$DIR" update tasks="$("$TODO_BIN" list --json)"`, skipped if `list --json` fails.
- Exit code: the todo operation's exit code (0 on success), 2 on bad usage. todo stdout is discarded; todo stderr passes through.
- `TODO_BIN` defaults to `$HOME/.local/bin/todo`; `EWW_BIN` defaults to `$HOME/.local/bin/eww`; `DIR` is the script's own resolved directory (the Eww config dir). Both env vars are overridable for tests.
  - [E1] `toggle`/`delete` ids must match `^[0-9]+$`, otherwise exit 2. Extra arguments exit 2. Bad usage does not refresh.
  - [E1] `refresh` exits non-zero if `list --json` fails. A failing `eww update` never changes the exit code.

### `eww/launch.sh` (E1), bash, executable
- Resolves `DIR` as above. If `"$EWW_BIN" --config "$DIR" ping` fails, starts `"$EWW_BIN" --config "$DIR" daemon` and waits (up to ~5 s) until ping succeeds. Then opens window `todo` unless it is already listed by `active-windows`. Idempotent. Exit non-zero with a message on stderr if the daemon never answers.
  - [E1] Extra env var `EWW_LAUNCH_TIMEOUT` (seconds, may be fractional, default `5`) sets how long to wait for `ping`. Exits 1 on timeout. A window counts as open when an `active-windows` line is `todo: <x>` or `<x>: todo`.

### `eww/install-autostart.sh` (E1), bash, executable
- Writes `${XDG_CONFIG_HOME:-$HOME/.config}/autostart/eww-todo.desktop` (Type=Application, Name=Eww To-Do, Exec=<absolute path of launch.sh>, X-KDE-autostart-phase=2 optional). Prints the path written.
  - [E1] Also writes `Terminal=false` and `X-KDE-autostart-phase=2`. Exec is the bare path when it has only `[A-Za-z0-9_/.+,:@=-]`, otherwise it is double-quoted and escaped per the Desktop Entry spec. Overwrites the file, so running it twice is safe.

### Yuck (E3)
- Window name `todo`. Variable `tasks`: `defpoll` every `5s` of `$HOME/.local/bin/todo list --json`, `:initial "[]"`. Row data: `{"id":int,"title":str,"done":bool}`.
- Actions call `${EWW_CONFIG_DIR}/action.sh ...` with `:timeout "5s"`.

## Messages / log
- [main/E0] DECISION (user): build Eww `master` pinned at `48f5aa8`, so `:focusable "ondemand"` is available and the widget has an add field. `~/src/eww` is checked out there.
- [main/E0] Branch created. Eww cloned to `~/src/eww`, tags up to v0.6.0. Build deps are not installed and need sudo; asked the user.
- [agent-scripts/E1] Done. `eww/action.sh`, `eww/launch.sh`, `eww/install-autostart.sh` (all +x) and `tests/test_eww_scripts.py` (63 tests, with a fake eww and a tmp DB). `uv run pytest -q`: 136 passed. Interface additions are in the E1 sub-bullets above: `EWW_LAUNCH_TIMEOUT`, strict id validation, and refresh exit codes. E3 note: the repository strips titles and rejects duplicate active titles, and both show up as exit 1 from `action.sh add`.
- [main/E1] Reviewed and reran: 136 passed. E1 accepted. Real-daemon behaviour of launch.sh gets checked in integration once E2 lands.
- [main/E2] All build deps installed (rustc/cargo 1.100.0 Fedora). Building `cargo build --release --locked --no-default-features --features=wayland` at `48f5aa8`; main runs the build directly (a single command, no agent needed). Binary goes to `~/.local/bin/eww`.
- [main/E2] Built in 2m16s. `~/.local/bin/eww --version` -> `eww 0.6.0 48f5aa8b379adf29da0b0bb9ca04164f65d8bdaa`. E3 unblocked.
- [agent-widget/E3] Done: `eww/eww.yuck`, `eww/eww.scss` (no comments). Window `todo`: layer-shell top-right, x 16px, y 48px, width 360px, `:stacking "bottom"`, `:exclusive false`, `:focusable "ondemand"`, `:monitor 0`, `:namespace "eww-todo"`. `defpoll tasks` 5s, `:initial "[]"`, runs `"$HOME/.local/bin/todo" list --json 2>/dev/null || echo '[]'`. No todo-path `defvar`: a defpoll command is a plain string in yuck (no `${}` interpolation), so a defvar could not reach it, and all actions go through action.sh.
- [agent-widget/E3] Rows are `button` glyphs (☐/☑) for toggle, a single-line ellipsized title with a tooltip showing the full title, and a `×` delete button. Done rows get class `done` (muted + strikethrough). All commands use `:timeout "5s"`. An empty list shows "No tasks.". The list sits in a `scroll` with `:height {min(n, 13) * 36}`, and rows are fixed at 36px, so the card grows to about 570px and then scrolls. The add field stays above the scroll.
- [agent-widget/E3] Add/clear: `:onaccept` is `'${EWW_CONFIG_DIR}/action.sh' add <<'EWW_TODO_TITLE_7F3A9C' && "$HOME/.local/bin/eww" --config '${EWW_CONFIG_DIR}' update todo_input=''` with `{}` on its own heredoc line. The input has `:value todo_input` (defvar ""). In the source, `ScopeGraph::update_value` does not compare old and new values, so `eww update todo_input=''` re-runs the `value` listener (`set_text("")`) even when the var is already "". The field is cleared only when the add succeeds, so a duplicate or invalid title stays in the field for editing. Known limitation of raw substitution: Eww also replaces `{0}` with the title, so a typed title containing the literal text `{0}` gets mangled (still harmless inside the heredoc). A title equal to the heredoc delimiter is not added.
- [agent-widget/E3] Real-binary check of launch.sh (for E1): the `eww daemon` client returns once the daemon is up (launch.sh took 1.3s in total), and the daemon detaches (own session, reparented). `active-windows` prints `todo: todo`, which matches launch.sh's parser. A second launch.sh run is a no-op. After `close todo`, `active-windows` prints an empty line, and launch.sh reopens the window. `reload` returns 0. No launch.sh changes needed.
- [agent-widget/E3] Verified with scratch DB `EWW_TODO_DB` (inherited by daemon, defpoll and action.sh): toggle, delete and add command strings taken from the yuck and run via `/bin/sh -c`; the title `Don't "x" $HOME ; `rm` ` arrived verbatim (the repository strips the trailing space); empty add -> rc 1, no change; screenshots of layout, done rows, empty state and 25 tasks; `--debug` daemon log shows no errors on open/reload. Screenshots used a scratch copy of the config with `:stacking "overlay"` because the bottom layer is hidden under maximized windows. Real clicks and typing were not tested (no ydotool/wtype), and neither was keyboard focus with `ondemand` on the bottom layer. Test daemons killed; pytest 136 passed.
- [main/integration] Reviewed yuck/scss and screenshots; no comments in eww/ files; no stray eww daemons; full suite 136 passed. Accepted known limits: literal `{0}` in a typed title is replaced by Eww, the heredoc marker as an exact title cannot be added, input has no placeholder. Pending: user hand-test of real clicks, typing with ondemand focus and wheel scrolling on the bottom layer.
- [main/integration] Real launch: widget mapped by KWin at 1544,48 360x131 on BelowLayer (above plasmashell desktop, below normal windows). User tiles windows over the whole screen, so it is covered. DECISION (user): keep `:stacking "bottom"` as planned; widget is seen on the bare desktop.
- [main/integration] FIX: Meta+D (Show Desktop) hid the widget because KWin maps a layer-shell surface namespace to a window type and `eww-todo` mapped to Normal (type 0). Changed `:namespace "desktop"` -> KWin type Desktop (1); verified via KWin script and a screenshot taken with Show Desktop active (widget stays visible). Still below normal windows as planned.
- [main/integration] FIX 2: with `"desktop"` KWin made the widget the active window on Show Desktop (focus jumped to it). Switched to `:namespace "dock"` (KWin type Dock, like Plasma panels): still visible during Show Desktop (screenshot real6.png), Show Desktop now activates the plasmashell desktop, widget takes focus only when clicked. Remaining quirk: KWin activates the widget once when its window is first mapped (launch/login). User confirmed typing into the add field works (4 tasks added via widget).
- [main/integration] DECISION (user): keep `:focusable "ondemand"`; clicking the widget focuses it. Split add-popup design deferred.
