<p><picture><source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/ArnabHira03/ArnabHira03/river/steady-banner-dark.svg"><img src="https://raw.githubusercontent.com/ArnabHira03/ArnabHira03/river/steady-banner-light.svg" width="100%" alt="Steady"></picture></p>

<p align="center"><b>A quiet daily checklist that lives on your desktop.</b><br>Tick off the things you do every day, and watch the streak grow.</p>

<p align="center">
  <img src="docs/screenshots/tasks-typical.png" alt="Today's checklist with progress ring and streak" width="300">
  &nbsp;&nbsp;
  <img src="docs/screenshots/stats-week.png" alt="Seven-day stats with per-task completion" width="300">
</p>



Most to-do apps are about finishing things once. This one is about the things you do every day: read, stretch, drink water, journal. Every task starts unticked each morning, every tick is kept as history, and the widget shows quietly how consistent you have been.

## Features

- **Daily checklist.** Tasks reset every local day. Completion is recorded per day, never overwritten.
- **Progress at a glance.** A ring shows today's progress, alongside the next open task, the week's completion rate and your current streak.
- **Multiple lists.** Keep separate lists such as Inbox and Work. One task can belong to several lists and is tracked once.
- **Stats tab.** Seven-day and month views with completion rate, done and tracked counts, active days, current and best streak, and a per-task breakdown.
- **Instant updates.** One long-running `steady watch` process feeds the widget, and every click refreshes it immediately.
- **Scriptable CLI.** Everything the widget does is available from the terminal, with `--json` output for scripting.
- **No dependencies.** Python 3.11 standard library and SQLite only.

## Gallery

<table>
  <tr>
    <th>Multiple lists</th>
    <th>Month at a glance</th>
    <th>Day complete</th>
  </tr>
  <tr>
    <td valign="top"><img src="docs/screenshots/lists.png" alt="Seven lists with Health active" width="250"></td>
    <td valign="top"><img src="docs/screenshots/stats-month.png" alt="Month stats" width="250"></td>
    <td valign="top"><img src="docs/screenshots/tasks-all-done.png" alt="Every task ticked for the day" width="250"></td>
  </tr>
</table>

## Requirements

- Linux with a Wayland compositor that supports layer-shell (developed on Fedora with KDE Plasma 6)
- [Eww](https://github.com/elkowar/eww) built with Wayland support, installed at `~/.local/bin/eww`
- Python 3.11 or newer
- [uv](https://docs.astral.sh/uv/)

## Installation

Install the `steady` command into `~/.local/bin`:

```sh
uv tool install --editable .
```

Start the widget:

```sh
eww/launch.sh
```

`launch.sh` starts the Eww daemon if needed and opens the `steady` window once. Set `EWW_BIN` to use a different Eww binary and `EWW_LAUNCH_TIMEOUT` to change how long it waits for the daemon (default 5 seconds).

To start the widget automatically when you log in:

```sh
eww/install-autostart.sh
```

This writes `~/.config/autostart/steady.desktop`, pointing at `launch.sh`.

## Using the CLI

The widget is a front end for the `steady` command. Commands act on the active list.

| Command | What it does |
|---|---|
| `steady add "Read 20 pages"` | Add a task, or link an existing task with that title into the active list |
| `steady list [--json]` | Show today's tasks in the active list |
| `steady toggle <id>` | Tick or untick a task for today |
| `steady update <id> "New title"` | Rename a task (untick it first if it is done) |
| `steady remove <id>` | Take a task out of the active list, deleting it if no other list uses it |
| `steady delete <id>` | Delete a task everywhere, history included |
| `steady lists [--json]` | Show all lists, with `*` marking the active one |
| `steady lists new <name>` | Create a list |
| `steady lists rename [--id] <list> <name>` | Rename a list, by name or by id |
| `steady lists delete [--id] <list>` | Delete a list and the tasks only it contained |
| `steady switch [--id] <list>` | Make a list active |
| `steady stats [--range week\|month] [--json]` | Show completion stats |
| `steady state` | Print the full widget state as one JSON line |
| `steady watch [--interval N]` | Print the state whenever it changes (used by the widget) |

Example:

```sh
$ steady stats
Last 7 days (2026-12-01 to 2026-12-07)
71%  40/56 done  7/7 active days
streak 11 · best 11
100%  7/7  No phone after 11
100%  7/7  Read 20 pages
 85%  6/7  Journal before bed
```

## How it works

```
 Steady ──click──▶ eww/action.sh ──▶ steady <command> ──▶ SQLite
     ▲                                                      │
     └────────────── steady watch (deflisten) ◀─────────────┘
```

<table>
  <tr>
    <td width="33%" valign="top">
      <h3> Storage</h3>
      <p>Everything lives in <b>one SQLite file</b>. No server, no account, no sync.</p>
      <p><code>~/.local/share/steady/steady.db</code></p>
      <sub>Follows <code>$XDG_DATA_HOME</code>. Override with <code>STEADY_DB</code>.</sub>
    </td>
    <td width="33%" valign="top">
      <h3> History</h3>
      <p>A tick is a <b>record of a day</b>, not a flag on a task. Nothing is ever overwritten.</p>
      <p><code>daily_tracking (task, date, done)</code></p>
      <sub>Tomorrow starts fresh, yesterday stays put, and every stat and streak is computed from this table.</sub>
    </td>
    <td width="33%" valign="top">
      <h3> Live feed</h3>
      <p>No polling timers in Eww. <b>One watcher</b> streams state, and clicks push updates instantly.</p>
      <p><code>steady watch</code> → <code>deflisten</code></p>
      <sub>After a click, <code>action.sh</code> runs the command and pushes a fresh <code>steady state</code> straight into Eww.</sub>
    </td>
  </tr>
</table>

## Project layout

```
src/todo_app/   CLI, storage, repository and stats
eww/            widget config (eww.yuck, eww.scss) and launch scripts
tests/          pytest suite
docs/           screenshots
```

## License

Released under the [MIT License](LICENSE). © 2026 Arnab Hira.
