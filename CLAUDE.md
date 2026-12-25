# Steady

A daily checklist widget for Wayland: an Eww widget in eww/ driven by the `steady` Python CLI, with SQLite storage.

# Commands
- Tests: uv run pytest -q
- One test file: uv run pytest tests/test_stats.py -q
- Lint: uv run ruff check . (add --fix for safe autofixes)
- Format: uv run ruff format .
- Install the CLI: uv tool install --editable .
- Start the widget: eww/launch.sh

# Conventions
- No third-party runtime dependencies. Python 3.11 standard library and SQLite only. pytest and ruff are dev-only.
- Completion is history: daily_tracking keeps one row per task per date, so streaks and stats can be computed. Never collapse it into a single done flag or delete past days.
- Schema changes go in as a new entry appended to MIGRATIONS in src/todo_app/db.py. Never edit an existing entry, since real databases have already run it.
- The widget updates through one long-running `steady watch` process (deflisten in eww/eww.yuck). Don't add defpoll or other polling.

# Gotchas
- The package is todo_app, but the project and command are steady. Don't rename the package.
- The real database is ~/.local/share/steady/steady.db. Tests use the db_file fixture in tests/conftest.py, which points STEADY_DB at a temp path. Any one-off script must set STEADY_DB too.
- Eww is expected at ~/.local/bin/eww. EWW_BIN overrides it.
- tests/test_eww_design.py compiles eww/eww.scss with its own `compile_scss` helper, so no sass install is needed. If eww.scss starts using SCSS features beyond variables, mixins without arguments and nesting, extend `compile_scss` rather than adding a sass dependency.
