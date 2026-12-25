import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
EWW_DIR = ROOT / "eww"
YUCK = EWW_DIR / "eww.yuck"
SCSS = EWW_DIR / "eww.scss"

CARET_DOWN = "\U000f0140"
CARET_UP = "\U000f0143"
CHART_BAR = "\U000f0128"
PLUS = "\U000f0415"
CLOSE = "\U000f0156"
PENCIL = "\U000f03eb"


def tokenize(text):
    tokens = []
    i = 0
    n = len(text)
    while i < n:
        c = text[i]
        if c.isspace():
            i += 1
        elif c == ";":
            j = i
            while j < n and text[j] != "\n":
                j += 1
            tokens.append(("comment", text[i:j]))
            i = j
        elif c in "()":
            tokens.append(c)
            i += 1
        elif c == '"':
            j = i + 1
            out = []
            while text[j] != '"':
                if text[j] == "\\" and text[j + 1] in '"\\':
                    out.append(text[j + 1])
                    j += 2
                else:
                    out.append(text[j])
                    j += 1
            tokens.append(("str", "".join(out)))
            i = j + 1
        elif c == "{":
            depth = 0
            quote = None
            j = i
            while True:
                ch = text[j]
                if quote:
                    if ch == "\\":
                        j += 1
                    elif ch == quote:
                        quote = None
                elif ch in "'\"":
                    quote = ch
                elif ch == "{":
                    depth += 1
                elif ch == "}":
                    depth -= 1
                    if depth == 0:
                        break
                j += 1
            tokens.append(("expr", text[i + 1 : j]))
            i = j + 1
        else:
            j = i
            while j < n and not text[j].isspace() and text[j] not in "()":
                j += 1
            tokens.append(("sym", text[i:j]))
            i = j
    return tokens


def parse(text):
    tokens = [
        tok
        for tok in tokenize(text)
        if not (isinstance(tok, tuple) and tok[0] == "comment")
    ]
    pos = 0

    def read():
        nonlocal pos
        tok = tokens[pos]
        pos += 1
        if tok == "(":
            items = []
            while tokens[pos] != ")":
                items.append(read())
            pos += 1
            return items
        return tok

    forms = []
    while pos < len(tokens):
        forms.append(read())
    return forms


def head(node):
    return (
        node[0][1]
        if isinstance(node, list) and node and isinstance(node[0], tuple)
        else None
    )


def attrs(node):
    out = {}
    i = 1
    while i < len(node):
        item = node[i]
        if (
            isinstance(item, tuple)
            and item[0] == "sym"
            and item[1].startswith(":")
            and i + 1 < len(node)
        ):
            out[item[1][1:]] = node[i + 1]
            i += 2
        else:
            i += 1
    return out


def children(node):
    out = []
    i = 1
    while i < len(node):
        item = node[i]
        if isinstance(item, tuple) and item[0] == "sym" and item[1].startswith(":"):
            i += 2
            continue
        out.append(item)
        i += 1
    return out


def walk(node):
    if isinstance(node, list):
        yield node
        for item in node:
            yield from walk(item)


def value(node, key):
    item = attrs(node).get(key)
    return item[1] if isinstance(item, tuple) else item


def class_names(class_value):
    names = set()
    for literal_a, literal_b in re.findall(
        r"\?\s*'([^']*)'\s*:\s*'([^']*)'", class_value
    ):
        names.update(literal_a.split())
        names.update(literal_b.split())
    static = re.sub(r"\$\{[^}]*\}", " ", class_value)
    names.update(static.split())
    return {name for name in names if re.fullmatch(r"[a-z][a-z-]*", name)}


def static_classes(node):
    raw = value(node, "class") or ""
    return set(re.sub(r"\$\{[^}]*\}", " ", raw).split())


@pytest.fixture(scope="module")
def forms():
    return parse(YUCK.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def nodes(forms):
    return [node for form in forms for node in walk(form) if head(node)]


@pytest.fixture(scope="module")
def widgets(forms):
    return {form[1][1]: form for form in forms if head(form) == "defwidget"}


def find(nodes, cls, kind=None):
    found = [
        node
        for node in nodes
        if cls in static_classes(node) and (kind is None or head(node) == kind)
    ]
    assert found, f"no widget with class {cls!r}"
    return found


def one(nodes, cls, kind=None):
    found = find(nodes, cls, kind)
    assert len(found) == 1, f"expected one {cls!r}, found {len(found)}"
    return found[0]


def descendants(node):
    return [item for item in walk(node) if head(item)][1:]


def commands(nodes):
    out = []
    for node in nodes:
        for key in ("onclick", "onaccept"):
            cmd = value(node, key)
            if cmd is not None:
                out.append((node, key, cmd))
    return out


def test_yuck_has_no_comments():
    tokens = tokenize(YUCK.read_text(encoding="utf-8"))
    assert [
        tok for tok in tokens if isinstance(tok, tuple) and tok[0] == "comment"
    ] == []
    assert tokenize("(box) ; note")[-1] == ("comment", "; note")


def test_yuck_parses_into_balanced_forms(forms):
    heads = [head(form) for form in forms]
    assert heads.count("defwindow") == 1
    assert {
        "steady-card",
        "today",
        "stats-view",
        "stat-tile",
        "stat-row",
        "task-row",
        "list-row",
    } <= {form[1][1] for form in forms if head(form) == "defwidget"}


def test_last_toggled_defvar_starts_empty(forms):
    defvars = {form[1][1]: form[2] for form in forms if head(form) == "defvar"}
    assert defvars["last_toggled"] == ("str", "")
    for name in (
        "todo_input",
        "view",
        "stats_range",
        "pending_delete",
        "renaming",
        "rename_input",
        "list_input",
    ):
        assert name in defvars


def test_window_is_380px_wide(forms):
    window = next(form for form in forms if head(form) == "defwindow")
    geometry = attrs(window)["geometry"]
    assert value(geometry, "width") == "380px"
    assert value(geometry, "anchor") == "top right"


def test_card_is_root_of_steady_card(widgets):
    body = children(widgets["steady-card"])[-1]
    assert head(body) == "box"
    assert "card" in static_classes(body)
    assert value(body, "orientation") == "v"


def test_header_holds_list_switch_date_and_stats_toggle(nodes):
    header = one(nodes, "header", "box")
    inside = descendants(header)
    classes = set().union(*(static_classes(node) for node in inside))
    assert {
        "list-switch",
        "heading",
        "caret",
        "date",
        "stats-toggle",
        "stats-text",
    } <= classes
    switch = one(nodes, "list-switch", "button")
    assert "${view == 'lists' ? 'open' : ''}" in value(switch, "class")
    toggle = one(nodes, "stats-toggle", "button")
    assert "${view == 'stats' ? 'open' : ''}" in value(toggle, "class")


def test_old_count_label_is_gone(nodes):
    assert not [node for node in nodes if "count" in static_classes(node)]


def test_date_label_formats_weekday_day_month(nodes):
    date = one(nodes, "date", "label")
    assert value(date, "text") == 'formattime(EWW_TIME, "%a %-d %b")'


def test_caret_is_nerd_font_chevron(nodes):
    caret = one(nodes, "caret", "label")
    assert static_classes(caret) == {"icon", "caret"}
    text = value(caret, "text")
    assert CARET_UP in text and CARET_DOWN in text
    assert "▾" not in text and "▴" not in text
    assert re.search(rf"view == \"lists\" \? \"{CARET_UP}\" : \"{CARET_DOWN}\"", text)
    assert value(caret, "visible") == 'view != "stats"'


def test_heading_reads_active_list_or_stats(nodes):
    heading = one(nodes, "heading", "label")
    text = value(heading, "text")
    assert text.startswith('view == "stats" ? "Stats"')
    assert '"To-do"' in text


def test_stats_toggle_uses_chart_bar_glyph_and_hides_word_in_stats(nodes):
    toggle = one(nodes, "stats-toggle", "button")
    labels = [node for node in descendants(toggle) if head(node) == "label"]
    icon = next(node for node in labels if "icon" in static_classes(node))
    assert value(icon, "text") == CHART_BAR
    text = one(nodes, "stats-text", "label")
    assert value(text, "text") == "Stats"
    assert value(text, "visible") == 'view != "stats"'
    inner = next(node for node in descendants(toggle) if head(node) == "box")
    assert value(inner, "spacing") == "6"


def test_today_row_shows_only_in_tasks_view_without_task_gate(widgets):
    today = widgets["today"]
    root = children(today)[-1]
    assert "today" in static_classes(root)
    assert value(root, "visible") == 'view == "tasks"'


def test_rings_are_concentric_with_a_4px_gap(nodes):
    rings = one(nodes, "rings", "overlay")
    week = one(nodes, "ring-week", "circular-progress")
    day = one(nodes, "ring-today", "circular-progress")
    assert children(rings)[:2] == [week, day]
    outer = int(value(week, "width"))
    inner = int(value(day, "width"))
    assert int(value(week, "height")) == outer == 84
    assert int(value(day, "height")) == inner == 64
    thickness = int(value(week, "thickness"))
    assert int(value(day, "thickness")) == thickness == 6
    assert (outer - inner) / 2 - thickness == 4
    assert value(day, "halign") == "center" and value(day, "valign") == "center"
    assert value(week, "value") == "week"
    assert value(day, "value") == "t.value"
    for ring in (week, day):
        assert value(ring, "start-at") == "75"
        assert value(ring, "clockwise") == "true"


def test_ring_label_centred_on_top(nodes):
    rings = one(nodes, "rings", "overlay")
    label = one(nodes, "ring-label", "label")
    assert children(rings)[-1] is label
    assert value(label, "text") == "t.ratio"
    assert value(label, "halign") == "center" and value(label, "valign") == "center"


def test_next_column_has_title_and_meta_without_caption(nodes):
    nxt = one(nodes, "next", "box")
    labels = [node for node in descendants(nxt) if head(node) == "label"]
    assert [static_classes(node) for node in labels] == [{"next-title"}, {"next-meta"}]
    for node in labels:
        assert value(node, "truncate") == "true"
        assert "visible" not in attrs(node)
    assert not [node for node in nodes if "next-caption" in static_classes(node)]


def test_tasks_view_has_no_empty_box(nodes):
    tasks = one(nodes, "tasks-view", "box")
    assert not [
        node
        for node in descendants(tasks)
        if static_classes(node) & {"empty", "empty-label"}
    ]
    assert '"No tasks."' in YUCK.read_text(encoding="utf-8")


def test_add_fields_wrap_plus_icon_and_input(nodes):
    fields = find(nodes, "add-field", "box")
    assert len(fields) == 2
    for field in fields:
        kids = children(field)
        assert [head(kid) for kid in kids] == ["label", "input"]
        assert static_classes(kids[0]) == {"icon", "add-icon"}
        assert value(kids[0], "text") == PLUS
        assert static_classes(kids[1]) == {"add"}
        assert value(kids[1], "hexpand") == "true"
        assert value(field, "spacing") == "8"
    new_list = one(nodes, "new-list", "box")
    assert fields[1] in descendants(new_list)
    assert value(fields[1], "hexpand") == "true"


def test_more_hint_appears_past_13_tasks(nodes):
    hint = one(nodes, "more-hint", "label")
    assert value(hint, "visible") == "arraylength(state.tasks) > 13"
    assert (
        value(hint, "text")
        == "${arraylength(state.tasks)} tasks · scroll for ${arraylength(state.tasks) - 13} more"
    )


def test_scroll_heights_keep_36px_row_formulas(nodes):
    heights = sorted(value(node, "height") for node in find(nodes, "list", "scroll"))
    assert heights == sorted(
        [
            "min(arraylength(state.tasks), 13) * 36",
            "min(max(arraylength(state.lists), 1), 13) * 36",
            "min(max(arraylength(r.tasks), 1), 13) * 36",
        ]
    )


def test_rows_are_36px_high(nodes):
    rows = find(nodes, "row", "box")
    assert len(rows) == 3
    for row in rows:
        assert value(row, "height") == "36"


def test_task_row_modifiers(widgets):
    row = children(widgets["task-row"])[-1]
    cls = value(row, "class")
    assert class_names(cls) == {"row", "done", "pending", "just"}
    assert "${task.done ? 'done' : ''}" in cls
    assert "${pending_delete == 'task:' + task.id ? 'pending' : ''}" in cls
    assert "${last_toggled == task.id ? 'just' : ''}" in cls


def test_task_row_children(widgets):
    row = children(widgets["task-row"])[-1]
    kids = children(row)
    assert [head(kid) for kid in kids] == ["button", "label", "button"]
    toggle, title, delete = kids
    assert static_classes(toggle) == {"toggle"}
    tick = children(toggle)[0]
    assert head(tick) == "box" and static_classes(tick) == {"tick"}
    assert value(tick, "width") == "16" and value(tick, "height") == "16"
    assert children(tick) == []
    assert static_classes(title) == {"title"}
    assert static_classes(delete) == {"delete"}


@pytest.mark.parametrize(
    "widget,prefix", [("task-row", "task:"), ("list-row", "list:")]
)
def test_delete_shows_close_glyph_or_confirm_text(widgets, widget, prefix):
    deletes = [
        node
        for node in walk(widgets[widget])
        if head(node) == "button" and "delete" in static_classes(node)
    ]
    assert len(deletes) == 1
    label = children(deletes[0])[0]
    key = "task.id" if prefix == "task:" else "item.id"
    assert (
        value(label, "class")
        == f"${{pending_delete == '{prefix}' + {key} ? '' : 'icon'}}"
    )
    assert (
        value(label, "text")
        == f'pending_delete == "{prefix}" + {key} ? "Delete?" : "{CLOSE}"'
    )


def test_list_row_modifiers_and_pencil(widgets):
    row = children(widgets["list-row"])[-1]
    assert class_names(value(row, "class")) == {
        "row",
        "list-row",
        "inbox",
        "active",
        "pending",
    }
    edits = [
        node
        for node in walk(row)
        if head(node) == "button" and "edit" in static_classes(node)
    ]
    assert len(edits) == 1
    icon = children(edits[0])[0]
    assert static_classes(icon) == {"icon"} and value(icon, "text") == PENCIL
    assert value(edits[0], "visible") == "pending_delete != 'list:' + item.id"


def test_stats_view_structure(widgets):
    view = widgets["stats-view"]
    classes = set().union(*(static_classes(node) for node in walk(view) if head(node)))
    assert {
        "stats-view",
        "range-switch",
        "range",
        "range-label",
        "empty",
        "empty-label",
        "tiles",
    } <= classes
    ranges = [
        node
        for node in walk(view)
        if head(node) == "button" and "range" in static_classes(node)
    ]
    assert [children(node)[0][1] for node in ranges] == ["7 days", "Month"]
    for node, name in zip(ranges, ("week", "month")):
        assert f"${{stats_range == '{name}' ? 'active' : ''}}" in value(node, "class")
    tiles = [node for node in walk(view) if head(node) == "stat-tile"]
    assert [value(node, "caption") for node in tiles] == [
        "completion",
        "done / tracked",
        "active days",
        "streak",
    ]


def test_stat_tile_and_stat_row(widgets):
    tile = children(widgets["stat-tile"])[-1]
    assert static_classes(tile) == {"tile"}
    assert [static_classes(kid) for kid in children(tile)] == [
        {"tile-value"},
        {"tile-caption"},
    ]
    row = children(widgets["stat-row"])[-1]
    assert static_classes(row) == {"row", "stat-row"}
    assert [static_classes(kid) for kid in children(row)] == [
        {"title"},
        {"stat-ratio"},
        {"stat-rate"},
    ]


def test_icon_labels_use_icon_class(nodes):
    glyph = re.compile(r"[\U000F0000-\U000FFFFF]")
    for node in nodes:
        if head(node) == "label" and glyph.search(value(node, "text") or ""):
            assert "icon" in class_names(value(node, "class") or ""), value(
                node, "text"
            )


def test_copy_is_unchanged():
    text = YUCK.read_text(encoding="utf-8")
    for copy in (
        '"Delete?"',
        '"No tasks."',
        '"No data yet."',
        '"New list"',
        '"7 days"',
        '"Month"',
    ):
        assert copy in text


def test_toggle_records_last_toggled(nodes):
    toggle = one(nodes, "toggle", "button")
    cmd = value(toggle, "onclick")
    assert cmd.endswith("update pending_delete='' last_toggled=${task.id}")


def test_every_reset_of_pending_delete_clears_last_toggled(nodes):
    checked = 0
    for node, key, cmd in commands(nodes):
        for update in re.findall(r"update ([^;]*)", cmd):
            if "pending_delete=''" not in update:
                continue
            checked += 1
            if "toggle" in static_classes(node):
                assert "last_toggled=${task.id}" in update
            else:
                assert "last_toggled=''" in update, update
    assert checked >= 9


def test_last_toggled_only_set_by_known_commands(nodes):
    for node, key, cmd in commands(nodes):
        for update in re.findall(r"update ([^;]*)", cmd):
            if "last_toggled" in update:
                assert "pending_delete=''" in update


def test_heredoc_markers_unchanged():
    text = YUCK.read_text(encoding="utf-8")
    for marker in (
        "EWW_TODO_TITLE_7F3A9C",
        "EWW_TODO_LIST_NEW_B62E1D",
        "EWW_TODO_LIST_RENAME_4D8E2B",
        "EWW_TODO_LIST_NAME_9C1F5A",
    ):
        assert text.count(marker) == 2


FAKE_EWW = """#!{python}
import json, os, sys
with open(os.environ["LOG"], "a", encoding="utf-8") as log:
    log.write(json.dumps(["eww"] + sys.argv[1:]) + "\\n")
"""

FAKE_ACTION = """#!{python}
import json, os, sys
with open(os.environ["LOG"], "a", encoding="utf-8") as log:
    log.write(json.dumps(["action"] + sys.argv[1:] + [sys.stdin.read() if not sys.stdin.isatty() else ""]) + "\\n")
"""


@pytest.fixture
def shell(tmp_path):
    home = tmp_path / "home"
    bin_dir = home / ".local" / "bin"
    bin_dir.mkdir(parents=True)
    config = tmp_path / "config"
    config.mkdir()
    eww = bin_dir / "eww"
    eww.write_text(FAKE_EWW.format(python=sys.executable))
    eww.chmod(0o755)
    action = config / "action.sh"
    action.write_text(FAKE_ACTION.format(python=sys.executable))
    action.chmod(0o755)
    log = tmp_path / "log.jsonl"
    environ = dict(os.environ, HOME=str(home), LOG=str(log))

    def run(cmd, substitutions):
        for key, replacement in substitutions.items():
            cmd = cmd.replace(key, replacement)
        cmd = cmd.replace("${EWW_CONFIG_DIR}", str(config))
        assert "${" not in cmd, cmd
        subprocess.run(
            ["sh", "-c", cmd], env=environ, check=True, stdin=subprocess.DEVNULL
        )
        if not log.exists():
            return []
        lines = [
            json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()
        ]
        log.unlink()
        return lines

    run.config = str(config)
    return run


def eww_update(call, config):
    assert call[:4] == ["eww", "--config", config, "update"]
    return dict(item.split("=", 1) for item in call[4:])


def test_toggle_command_runs_and_sets_last_toggled(nodes, shell):
    cmd = value(one(nodes, "toggle", "button"), "onclick")
    calls = shell(cmd, {"${task.id}": "7"})
    assert calls[0][:3] == ["action", "toggle", "7"]
    assert eww_update(calls[1], shell.config) == {
        "pending_delete": "",
        "last_toggled": "7",
    }


def test_task_delete_first_click_asks_then_confirm_clears_last_toggled(widgets, shell):
    delete = next(
        node
        for node in walk(widgets["task-row"])
        if head(node) == "button" and "delete" in static_classes(node)
    )
    cmd = value(delete, "onclick")
    first = shell(
        cmd, {"${task.shared}": "false", "${pending_delete}": "", "${task.id}": "7"}
    )
    assert len(first) == 1
    assert eww_update(first[0], shell.config) == {"pending_delete": "task:7"}
    second = shell(
        cmd,
        {"${task.shared}": "false", "${pending_delete}": "task:7", "${task.id}": "7"},
    )
    assert second[0][:3] == ["action", "remove", "7"]
    assert eww_update(second[1], shell.config) == {
        "pending_delete": "",
        "last_toggled": "",
    }
    shared = shell(
        cmd, {"${task.shared}": "true", "${pending_delete}": "", "${task.id}": "7"}
    )
    assert shared[0][:3] == ["action", "remove", "7"]


@pytest.mark.parametrize("view,target", [("tasks", "lists"), ("lists", "tasks")])
def test_list_switch_command_flips_view_and_clears_last_toggled(
    nodes, shell, view, target
):
    cmd = value(one(nodes, "list-switch", "button"), "onclick")
    calls = shell(cmd, {"${view == 'lists' ? 'tasks' : 'lists'}": target})
    assert eww_update(calls[0], shell.config) == {
        "view": target,
        "pending_delete": "",
        "renaming": "",
        "last_toggled": "",
    }


def test_stats_toggle_command_resets_range_and_last_toggled(nodes, shell):
    cmd = value(one(nodes, "stats-toggle", "button"), "onclick")
    calls = shell(cmd, {"${view == 'stats' ? 'tasks' : 'stats'}": "stats"})
    assert eww_update(calls[0], shell.config) == {
        "view": "stats",
        "stats_range": "week",
        "pending_delete": "",
        "renaming": "",
        "last_toggled": "",
    }


def test_add_command_passes_title_and_clears_state(nodes, shell):
    tasks = one(nodes, "tasks-view", "box")
    add = next(node for node in descendants(tasks) if head(node) == "input")
    cmd = value(add, "onaccept").replace("{}", "Buy $milk `now`")
    calls = shell(cmd, {})
    assert calls[0] == ["action", "add", "Buy $milk `now`\n"]
    assert eww_update(calls[1], shell.config) == {
        "todo_input": "",
        "pending_delete": "",
        "last_toggled": "",
    }


def test_new_list_command_clears_last_toggled(nodes, shell):
    new_list = one(nodes, "new-list", "box")
    add = next(node for node in descendants(new_list) if head(node) == "input")
    calls = shell(value(add, "onaccept").replace("{}", "Work"), {})
    assert calls[0] == ["action", "list-new", "Work\n"]
    assert eww_update(calls[1], shell.config)["last_toggled"] == ""


def jq_programs(widgets):
    card = widgets["steady-card"]
    today = next(node for node in walk(card) if head(node) == "today")
    stats = next(node for node in walk(card) if head(node) == "stats-view")

    def program(expr):
        match = re.fullmatch(r"jq\((.+?), '(.*?)'(?:, '(r)')?\)", expr, re.DOTALL)
        assert match, expr
        return match.group(1), match.group(2), match.group(3) == "r"

    out = {
        "today": program(value(today, "t")),
        "week": program(value(today, "week")),
        "meta": program(value(today, "meta")),
        "streak": program(value(stats, "streak")),
    }
    r_expr = value(stats, "r")
    match = re.fullmatch(
        r"jq\(stats_range == \"month\" \? state\.stats\.month : state\.stats\.week, '(.*)'\)",
        r_expr,
        re.DOTALL,
    )
    assert match
    out["range"] = ("range", match.group(1), False)
    for node in walk(card):
        if (
            head(node) == "for"
            and isinstance(node[3], tuple)
            and node[3][1].startswith("jq(state.lists")
        ):
            out["lists"] = program(node[3][1])
    return out


@pytest.fixture(scope="module")
def jq(widgets):
    binary = shutil.which("jq")
    if not binary:
        pytest.skip("jq not installed")
    programs = jq_programs(widgets)

    def run(name, data):
        _, program, raw = programs[name]
        result = subprocess.run(
            [binary, "-c", *(["-r"] if raw else []), program],
            input=json.dumps(data),
            capture_output=True,
            text=True,
            check=True,
        )
        out = result.stdout.rstrip("\n")
        return out if raw else json.loads(out)

    return run


def task(id, title, done):
    return {"id": id, "title": title, "done": done, "shared": False}


def test_today_with_no_tasks(jq):
    assert jq("today", []) == {
        "total": 0,
        "ratio": "0/0",
        "value": 0,
        "alldone": False,
        "next": "No tasks.",
    }


def test_today_with_mixed_tasks_points_at_first_open(jq):
    result = jq(
        "today", [task(1, "Read", True), task(2, "Run", False), task(3, "Cook", False)]
    )
    assert result["ratio"] == "1/3"
    assert result["total"] == 3
    assert result["value"] == pytest.approx(100 / 3)
    assert result["alldone"] is False
    assert result["next"] == "Run"


def test_today_all_done(jq):
    result = jq("today", [task(1, "Read", True), task(2, "Run", True)])
    assert result["ratio"] == "2/2"
    assert result["value"] == 100
    assert result["alldone"] is True
    assert result["next"] == "All done today"


def test_today_none_done(jq):
    result = jq("today", [task(1, "Read", False)])
    assert result["value"] == 0
    assert result["next"] == "Read"


@pytest.mark.parametrize(
    "stats,expected",
    [
        ({"streak": {"current": 0, "best": 0}, "week": None, "month": None}, 0),
        ({"streak": {"current": 0, "best": 0}, "week": {"rate": None}}, 0),
        ({"streak": {"current": 0, "best": 0}, "week": {"rate": 80}}, 80),
    ],
)
def test_week_ring_value(jq, stats, expected):
    assert jq("week", stats) == expected


@pytest.mark.parametrize(
    "stats,expected",
    [
        ({"streak": {"current": 0, "best": 0}, "week": None}, "Week — · streak 0 days"),
        (
            {"streak": {"current": 3, "best": 5}, "week": {"rate": None}},
            "Week — · streak 3 days",
        ),
        (
            {"streak": {"current": 3, "best": 5}, "week": {"rate": 80}},
            "Week 80% · streak 3 days",
        ),
        ({"week": {"rate": 0}}, "Week 0% · streak 0 days"),
    ],
)
def test_next_meta_line(jq, stats, expected):
    assert jq("meta", stats) == expected


def test_streak_tile(jq):
    assert jq("streak", {"streak": {"current": 4, "best": 9}}) == "4 · best 9"
    assert jq("streak", {}) == "0 · best 0"


def test_range_with_no_data(jq):
    assert jq("range", None) == {
        "label": "",
        "tracked": 0,
        "rate": "—",
        "ratio": "0/0",
        "active": "0/0",
        "tasks": [],
    }


def test_range_with_data(jq):
    data = {
        "label": "Last 7 days",
        "done": 5,
        "tracked": 8,
        "rate": 62,
        "active_days": 4,
        "days": 7,
        "tasks": [
            {"id": 1, "title": "Read", "done": 5, "tracked": 7, "rate": 71},
            {"id": 2, "title": "New", "done": 0, "tracked": 0, "rate": None},
        ],
    }
    assert jq("range", data) == {
        "label": "Last 7 days",
        "tracked": 8,
        "rate": "62%",
        "ratio": "5/8",
        "active": "4/7",
        "tasks": [
            {"title": "Read", "ratio": "5/7", "rate": "71%"},
            {"title": "New", "ratio": "0/0", "rate": "—"},
        ],
    }


def test_lists_mark_first_as_inbox(jq):
    lists = [
        {"id": 1, "name": "Inbox", "active": False},
        {"id": 4, "name": "Work", "active": True},
    ]
    assert [item["inbox"] for item in jq("lists", lists)] == [True, False]


def test_programs_accept_real_state_output(jq, db_file):
    env = dict(os.environ, STEADY_DB=str(db_file))
    for title in ("Read", "Run"):
        subprocess.run(
            [sys.executable, "-m", "todo_app", "add", title],
            env=env,
            check=True,
            capture_output=True,
        )
    subprocess.run(
        [sys.executable, "-m", "todo_app", "toggle", "1"],
        env=env,
        check=True,
        capture_output=True,
    )
    state = json.loads(
        subprocess.run(
            [sys.executable, "-m", "todo_app", "state"],
            env=env,
            check=True,
            capture_output=True,
            text=True,
        ).stdout
    )
    today = jq("today", state["tasks"])
    assert today["ratio"] == "1/2"
    assert today["next"] == "Run"
    assert isinstance(jq("week", state["stats"]), (int, float))
    assert jq("meta", state["stats"]).startswith("Week ")
    for name in ("week", "month"):
        result = jq("range", state["stats"][name])
        assert result["tracked"] == 2
        assert result["ratio"] == "1/2"
        assert {row["title"] for row in result["tasks"]} == {"Read", "Run"}


def scss_variables():
    out = {}
    for name, raw in re.findall(
        r"^\$([\w-]+):\s*([^;]+);", SCSS.read_text(encoding="utf-8"), re.MULTILINE
    ):
        out[name] = raw.strip()
    return out


def to_rgba(raw):
    raw = raw.strip()
    if raw.startswith("#"):
        hexa = raw[1:]
        return tuple(int(hexa[i : i + 2], 16) for i in (0, 2, 4)) + (1.0,)
    match = re.fullmatch(r"rgba\((\d+),\s*(\d+),\s*(\d+),\s*([\d.]+)\)", raw)
    assert match, raw
    return tuple(int(match.group(i)) for i in (1, 2, 3)) + (float(match.group(4)),)


def over(top, bottom):
    alpha = top[3]
    return tuple(top[i] * alpha + bottom[i] * (1 - alpha) for i in range(3)) + (1.0,)


def luminance(color):
    def channel(c):
        c = c / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (channel(c) for c in color[:3])
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b):
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


@pytest.fixture(scope="module")
def palette():
    variables = scss_variables()
    return {
        name: to_rgba(raw)
        for name, raw in variables.items()
        if raw.startswith(("#", "rgba"))
    }


def surface(palette, *layers):
    color = palette["ground"]
    for layer in layers:
        color = over(palette[layer], color)
    return color


TEXT_PAIRS = [
    ("ink", ()),
    ("soft", ()),
    ("mute", ()),
    ("done", ()),
    ("ink", ("raise",)),
    ("soft", ("raise",)),
    ("mute", ("raise",)),
    ("ink", ("raise-hover",)),
    ("soft", ("raise-hover",)),
    ("ink", ("wash",)),
    ("done", ("wash",)),
    ("ink", ("just-tint",)),
    ("done", ("just-tint",)),
    ("ink", ("rose-row",)),
    ("ink", ("raise", "rose-row")),
    ("brass", ("raise", "brass-tint")),
    ("brass", ("brass-tint",)),
    ("ground", ("rose",)),
    ("ground", ("rose-hover",)),
    ("rose", ("rose-tint",)),
    ("brass", ("wash",)),
]


@pytest.mark.parametrize(
    "fg,layers",
    TEXT_PAIRS,
    ids=lambda item: "+".join(item) if isinstance(item, tuple) else item,
)
def test_text_contrast_meets_aa(palette, fg, layers):
    ratio = contrast(palette[fg], surface(palette, *layers))
    assert ratio >= 4.5, f"{fg} on {'+'.join(('ground',) + layers)} is {ratio:.2f}:1"


@pytest.mark.parametrize(
    "fg,layers",
    [
        ("brass", ()),
        ("sage", ()),
        ("mute", ()),
        ("brass", ("raise",)),
        ("sage", ("just-tint",)),
    ],
)
def test_non_text_contrast_meets_3_to_1(palette, fg, layers):
    ratio = contrast(palette[fg], surface(palette, *layers))
    assert ratio >= 3, f"{fg} on {'+'.join(('ground',) + layers)} is {ratio:.2f}:1"


def test_documented_ratios_match(palette):
    assert contrast(palette["mute"], palette["ground"]) == pytest.approx(5.70, abs=0.02)
    assert contrast(palette["soft"], palette["ground"]) == pytest.approx(6.92, abs=0.02)
    assert contrast(palette["rose"], palette["ground"]) == pytest.approx(5.61, abs=0.02)
    assert contrast(palette["done"], palette["ground"]) == pytest.approx(7.08, abs=0.02)
    assert contrast(palette["ink"], surface(palette, "just-tint")) == pytest.approx(
        8.49, abs=0.05
    )
    assert contrast(palette["done"], surface(palette, "just-tint")) == pytest.approx(
        4.86, abs=0.05
    )


def test_undershoot_gradient_uses_ground(palette):
    text = SCSS.read_text(encoding="utf-8")
    r, g, b, _ = palette["ground"]
    assert text.count(f"rgba({r}, {g}, {b}, 0.95), rgba({r}, {g}, {b}, 0)") == 2


def test_scss_has_no_comments():
    text = SCSS.read_text(encoding="utf-8")
    assert "//" not in re.sub(r"url\([^)]*\)", "", text)
    assert "/*" not in text


SCSS_VARIABLE = re.compile(r"^\$([\w-]+):\s*([^;]+);", re.MULTILINE)
SCSS_MIXIN = re.compile(r"@mixin ([\w-]+)\s*\{")
SCSS_INCLUDE = re.compile(r"@include ([\w-]+);")
SCSS_REFERENCE = re.compile(r"\$([\w-]+)")


def _closing_brace(text, open_index):
    depth = 0
    for index in range(open_index, len(text)):
        if text[index] == "{":
            depth += 1
        elif text[index] == "}":
            depth -= 1
            if depth == 0:
                return index
    raise ValueError("unbalanced braces")


def _scss_block(text):
    declarations, children = [], []
    buffer, index = "", 0
    while index < len(text):
        char = text[index]
        if char == "{":
            end = _closing_brace(text, index)
            children.append((buffer.strip(), _scss_block(text[index + 1 : end])))
            buffer = ""
            index = end + 1
            continue
        if char == ";":
            if buffer.strip():
                declarations.append(buffer.strip())
            buffer = ""
        else:
            buffer += char
        index += 1
    if buffer.strip():
        declarations.append(buffer.strip())
    return declarations, children


def _scss_selectors(header, parents):
    selectors = []
    for part in header.split(","):
        part = " ".join(part.split())
        for parent in parents or [""]:
            if "&" in part:
                selectors.append(part.replace("&", parent))
            elif parent:
                selectors.append(f"{parent} {part}")
            else:
                selectors.append(part)
    return selectors


def _scss_emit(children, parents, out):
    for header, (declarations, nested) in children:
        selectors = _scss_selectors(header, parents)
        if declarations:
            body = "".join(f"  {decl};\n" for decl in declarations)
            out.append(f"{', '.join(selectors)} {{\n{body}}}\n")
        _scss_emit(nested, selectors, out)


def compile_scss(text):
    variables = {name: raw.strip() for name, raw in SCSS_VARIABLE.findall(text)}
    text = SCSS_VARIABLE.sub("", text)
    mixins = {}
    while match := SCSS_MIXIN.search(text):
        brace = match.end() - 1
        end = _closing_brace(text, brace)
        mixins[match.group(1)] = text[brace + 1 : end]
        text = text[: match.start()] + text[end + 1 :]
    while match := SCSS_INCLUDE.search(text):
        text = text[: match.start()] + mixins[match.group(1)] + text[match.end() :]
    text = SCSS_REFERENCE.sub(lambda match: variables[match.group(1)], text)
    out = []
    _scss_emit(_scss_block(text)[1], [], out)
    return "".join(out)


@pytest.fixture(scope="module")
def css():
    return compile_scss(SCSS.read_text(encoding="utf-8"))


def css_rules(css):
    rules = {}
    for selectors, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
        declarations = {}
        for decl in body.split(";"):
            if ":" in decl:
                key, val = decl.split(":", 1)
                declarations[key.strip()] = val.strip()
        for selector in selectors.split(","):
            selector = " ".join(selector.split())
            rules.setdefault(selector, {}).update(declarations)
    return rules


@pytest.fixture(scope="module")
def rules(css):
    return css_rules(css)


GTK_CHECK = """
import sys
import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk
errors = []
provider = Gtk.CssProvider()
provider.connect("parsing-error", lambda p, section, error: errors.append(f"{section.get_start_line() + 1}: {error.message}"))
try:
    provider.load_from_data(sys.stdin.buffer.read())
except Exception as exc:
    errors.append(str(exc))
print("\\n".join(errors))
sys.exit(1 if errors else 0)
"""


def system_python_with_gtk():
    for candidate in ("/usr/bin/python3", shutil.which("python3")):
        if not candidate:
            continue
        probe = subprocess.run(
            [
                candidate,
                "-I",
                "-c",
                "import gi; gi.require_version('Gtk', '3.0'); from gi.repository import Gtk",
            ],
            capture_output=True,
            check=False,
        )
        if probe.returncode == 0:
            return candidate
    return None


def test_compiled_css_parses_in_gtk3(css):
    python = system_python_with_gtk()
    if not python:
        pytest.skip("PyGObject with GTK 3 not available")
    env = {
        key: val
        for key, val in os.environ.items()
        if key not in ("DISPLAY", "WAYLAND_DISPLAY")
    }
    result = subprocess.run(
        [python, "-I", "-c", GTK_CHECK],
        input=css.encode(),
        capture_output=True,
        env=env,
        check=False,
    )
    assert result.returncode == 0, result.stdout.decode() + result.stderr.decode()


def test_gtk_check_catches_unsupported_css():
    python = system_python_with_gtk()
    if not python:
        pytest.skip("PyGObject with GTK 3 not available")
    result = subprocess.run(
        [python, "-I", "-c", GTK_CHECK],
        input=b".x { display: flex; }",
        capture_output=True,
        check=False,
    )
    assert result.returncode == 1


def test_css_avoids_properties_gtk3_lacks(css):
    properties = set(re.findall(r"^\s*([a-z-]+)\s*:", css, re.MULTILINE))
    assert not properties & {
        "display",
        "flex",
        "flex-direction",
        "grid",
        "grid-template-columns",
        "transform",
        "position",
        "z-index",
        "gap",
    }
    for selector in ("::before", "::after", ":focus-within", ":has("):
        assert selector not in css


def test_css_fonts_and_weights(rules, css):
    families = set(re.findall(r"font-family:\s*([^;]+);", css))
    assert families == {'"Inter", sans-serif', '"JetBrainsMono Nerd Font"'}
    assert set(re.findall(r"font-weight:\s*([^;]+);", css)) == {"400", "600"}
    assert rules[".icon"]["font-family"] == '"JetBrainsMono Nerd Font"'
    assert rules[".card"]["font-family"] == '"Inter", sans-serif'


def test_every_class_in_scss_exists_in_yuck(nodes, css):
    used = set()
    for node in nodes:
        raw = value(node, "class")
        if raw:
            used |= class_names(raw)
    styled = set(re.findall(r"\.([a-z][a-z-]*)", re.sub(r"\d+\.\d+|\.\d+", "", css)))
    styled -= {"top", "bottom"}
    assert styled <= used, styled - used


def test_designed_classes_are_styled(rules):
    selectors = " ".join(rules)
    for cls in (
        "card",
        "header",
        "list-switch",
        "heading",
        "caret",
        "date",
        "stats-toggle",
        "today",
        "ring-week",
        "ring-today",
        "ring-label",
        "next-title",
        "next-meta",
        "add-field",
        "add-icon",
        "add",
        "rename",
        "more-hint",
        "row",
        "just",
        "pending",
        "done",
        "toggle",
        "tick",
        "title",
        "delete",
        "edit",
        "list-row",
        "list-name",
        "range-switch",
        "range",
        "range-label",
        "tile",
        "tile-value",
        "tile-caption",
        "stat-ratio",
        "stat-rate",
        "empty-label",
        "new-list-label",
    ):
        assert re.search(rf"\.{re.escape(cls)}(?![\w-])", selectors), cls


def assert_color(rules, selector, prop, palette, token):
    assert to_rgba(rules[selector][prop]) == palette[token], f"{selector} {prop}"


def test_card(rules, palette):
    card = rules[".card"]
    assert_color(rules, ".card", "background-color", palette, "ground")
    assert_color(rules, ".card", "color", palette, "ink")
    assert card["border-radius"] == "16px"
    assert card["padding"] == "16px"


def test_rings_colours_and_tracks(rules, palette):
    assert_color(rules, ".ring-week", "color", palette, "brass")
    assert_color(rules, ".ring-week", "background-color", palette, "brass-track")
    assert_color(rules, ".ring-today", "color", palette, "sage")
    assert_color(rules, ".ring-today", "background-color", palette, "sage-track")
    assert rules[".ring-label"]["font-feature-settings"] == '"tnum"'
    assert rules[".ring-label"]["font-weight"] == "600"


def test_next_title_and_meta(rules, palette):
    assert_color(rules, ".next-title", "color", palette, "ink")
    assert rules[".next-title"]["font-weight"] == "600"
    assert_color(rules, ".next-meta", "color", palette, "soft")
    assert ".next-caption" not in rules


def test_caret_is_ink_and_turns_brass(rules, palette):
    assert rules[".caret"]["font-size"] == "14px"
    assert_color(rules, ".caret", "color", palette, "ink")
    assert_color(rules, ".list-switch:hover .caret", "color", palette, "brass")
    assert_color(rules, ".list-switch.open .caret", "color", palette, "brass")


def test_stats_toggle_open_state(rules, palette):
    assert rules[".stats-toggle"]["min-width"] == "64px"
    assert_color(rules, ".stats-toggle.open", "background-color", palette, "raise")
    assert_color(rules, ".stats-toggle.open .icon", "color", palette, "brass")


def test_add_field_is_the_visible_box(rules, palette):
    assert_color(rules, ".add-field", "background-color", palette, "raise")
    assert rules[".add-field"]["border-radius"] == "10px"
    assert_color(rules, ".add-field:hover", "background-color", palette, "raise-hover")
    assert rules[".add"]["background-color"] == "transparent"
    assert rules[".add"]["border"] == "none"
    assert_color(rules, ".add", "color", palette, "soft")
    assert_color(rules, ".add:focus", "color", palette, "ink")
    assert_color(rules, ".add-field:hover .add-icon", "color", palette, "brass")
    assert rules[".add-icon"]["min-width"] == "16px"


def test_task_text_edge_lines_up(rules):
    def px(raw):
        return int(raw.rstrip("px"))

    border = 1
    field_pad = px(rules[".add-field"]["padding"].split()[3])
    icon = px(rules[".add-icon"]["min-width"])
    add_edge = field_pad + border + icon + px(rules[".add-icon"]["margin-right"]) + 8
    row_pad = px(rules[".row"]["padding"].split()[1])
    toggle = px(rules[".toggle"]["min-width"])
    title_edge = row_pad + border + toggle + border + 12
    assert add_edge == title_edge == 44
    assert px(rules[".more-hint"]["padding-left"]) == 44
    assert px(rules[".tasks-view .empty-label"]["padding-left"]) == 44
    assert field_pad + border + icon / 2 == row_pad + border + toggle / 2


def test_row_states(rules, palette):
    assert rules[".row"]["min-height"] == "36px"
    assert_color(rules, ".row.just", "background-color", palette, "just-tint")
    assert_color(rules, ".row.pending", "background-color", palette, "rose-row")
    assert_color(rules, ".row.done .title", "color", palette, "done")
    assert rules[".row.done .title"]["text-decoration"] == "line-through"


def test_tick_is_round_and_fills_when_done(rules, palette):
    assert rules[".tick"]["border-radius"] == "999px"
    assert rules[".tick"]["background-color"] == "transparent"
    assert rules[".tick"]["border"] == f"1.5px solid {scss_variables()['mute']}"
    assert_color(rules, ".row.done .tick", "background-color", palette, "sage")
    assert_color(rules, ".row.done .tick", "border-color", palette, "sage")
    assert_color(rules, ".toggle:focus .tick", "border-color", palette, "brass")


def test_task_delete_rests_faint_and_wakes(rules):
    assert rules[".tasks-view .delete"]["opacity"] == "0.35"
    for selector in (
        ".tasks-view .row:hover .delete",
        ".tasks-view .row.pending .delete",
        ".tasks-view .delete:hover",
        ".tasks-view .delete:focus",
    ):
        assert rules[selector]["opacity"] == "1", selector
    assert "opacity" in rules[".delete"]["transition-property"]


def test_delete_confirm_pill(rules, palette):
    pill = rules[".row.pending .delete"]
    assert_color(rules, ".row.pending .delete", "background-color", palette, "rose")
    assert_color(rules, ".row.pending .delete", "color", palette, "ground")
    assert pill["font-family"] == '"Inter", sans-serif'
    assert pill["font-weight"] == "600"
    assert_color(
        rules, ".row.pending .delete:hover", "background-color", palette, "rose-hover"
    )


def test_list_rows(rules, palette):
    assert_color(rules, ".list-row.active", "background-color", palette, "raise")
    assert rules[".list-row.active .title"]["font-weight"] == "600"
    assert_color(
        rules, ".list-row.active.pending", "background-color", palette, "rose-row"
    )
    assert palette["raise"] != surface(palette, "rose-row")
    assert_color(rules, ".list-name:hover .title", "color", palette, "brass")


def test_stats_tiles_are_bare(rules, palette):
    tile = rules[".tile"]
    assert tile["background-color"] == "transparent"
    assert tile["border"] == "none"
    assert tile["border-radius"] == "0"
    assert tile["padding"] == "4px"
    assert rules[".tile-value"]["font-size"] == "20px"
    assert rules[".tile-value"]["font-weight"] == "600"
    assert rules[".tile-value"]["font-feature-settings"] == '"tnum"'
    assert_color(rules, ".tile-caption", "color", palette, "soft")


def test_stat_rate_is_ink_not_brass(rules, palette):
    assert_color(rules, ".stat-rate", "color", palette, "ink")
    assert rules[".stat-rate"]["font-weight"] == "600"
    assert_color(rules, ".stat-ratio", "color", palette, "soft")


def test_range_switch(rules, palette):
    assert_color(rules, ".range-switch", "background-color", palette, "raise")
    assert_color(rules, ".range.active", "background-color", palette, "brass-tint")
    assert_color(rules, ".range.active", "color", palette, "brass")


def test_focus_rings_are_brass(rules, palette):
    for selector in (
        ".list-switch:focus",
        ".stats-toggle:focus",
        ".toggle:focus",
        ".edit:focus",
        ".delete:focus",
        ".range:focus",
        ".rename:focus",
        ".list-name:focus",
    ):
        assert_color(rules, selector, "border-color", palette, "brass")


def test_overflow_cue_on_list_scroll(rules):
    for side in ("top", "bottom"):
        rule = rules[f".list undershoot.{side}"]
        assert rule["background-image"].startswith("linear-gradient(")
        assert rule["background-size"] == "100% 20px"


def test_transitions_settle_at_180ms(rules):
    timed = [rule for rule in rules.values() if "transition-duration" in rule]
    assert len(timed) >= 15
    for rule in timed:
        assert rule["transition-duration"] == "180ms"
        assert rule["transition-timing-function"] == "cubic-bezier(0.16, 1, 0.3, 1)"


def test_radii_come_from_the_scale(css):
    allowed = {"0", "4px", "8px", "10px", "16px", "999px"}
    assert set(re.findall(r"border-radius:\s*([^;]+);", css)) <= allowed
