import sqlite3
from datetime import date, timedelta

MONTH_NAMES = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)

WEEK_LABEL = "Last 7 days"


def _rate(done: int, tracked: int) -> int | None:
    if tracked == 0:
        return None
    return done * 100 // tracked


def _task_key(item: dict) -> tuple:
    rate = item["rate"]
    return (rate is None, -(rate or 0), item["title"].casefold(), item["id"])


def range_stats(
    conn: sqlite3.Connection, start: str, end: str, today: str
) -> dict:
    first = date.fromisoformat(start)
    last = date.fromisoformat(end)
    totals = conn.execute(
        "SELECT COALESCE(SUM(is_done), 0), COUNT(*), "
        "COUNT(DISTINCT CASE WHEN is_done = 1 THEN date END) "
        "FROM daily_tracking WHERE date BETWEEN ? AND ?",
        (start, end),
    ).fetchone()
    done, tracked, active_days = totals[0], totals[1], totals[2]
    rows = conn.execute(
        "SELECT t.id, t.title, SUM(d.is_done), COUNT(*) "
        "FROM daily_tracking d JOIN tasks t ON t.id = d.task_id "
        "WHERE d.date BETWEEN ? AND ? "
        "GROUP BY t.id, t.title",
        (start, end),
    ).fetchall()
    tasks = [
        {
            "id": row[0],
            "title": row[1],
            "done": row[2],
            "tracked": row[3],
            "rate": _rate(row[2], row[3]),
        }
        for row in rows
    ]
    tasks.sort(key=_task_key)
    return {
        "label": range_label(start, end, today),
        "from": start,
        "to": end,
        "done": done,
        "tracked": tracked,
        "rate": _rate(done, tracked),
        "active_days": active_days,
        "days": (last - first).days + 1,
        "tasks": tasks,
    }


def streaks(conn: sqlite3.Connection, today: str) -> dict:
    rows = conn.execute(
        "SELECT DISTINCT date FROM daily_tracking "
        "WHERE is_done = 1 AND date <= ? ORDER BY date",
        (today,),
    ).fetchall()
    days = [date.fromisoformat(row[0]) for row in rows]
    best = 0
    run = 0
    previous = None
    for day in days:
        consecutive = previous is not None and day - previous == timedelta(days=1)
        run = run + 1 if consecutive else 1
        best = max(best, run)
        previous = day
    end = date.fromisoformat(today)
    current = 0
    if previous is not None and end - previous <= timedelta(days=1):
        current = run
    return {"current": current, "best": best}


def week_bounds(today: str) -> tuple[str, str]:
    end = date.fromisoformat(today)
    return (end - timedelta(days=6)).isoformat(), today


def month_bounds(today: str) -> tuple[str, str]:
    end = date.fromisoformat(today)
    return end.replace(day=1).isoformat(), today


def month_label(today: str) -> str:
    day = date.fromisoformat(today)
    return f"{MONTH_NAMES[day.month - 1]} {day.year:04d}"


def range_label(start: str, end: str, today: str) -> str:
    if (start, end) == week_bounds(today):
        return WEEK_LABEL
    if (start, end) == month_bounds(today):
        return month_label(today)
    return f"{start} to {end}"


def week_stats(conn: sqlite3.Connection, today: str) -> dict:
    return {**range_stats(conn, *week_bounds(today), today), "label": WEEK_LABEL}


def month_stats(conn: sqlite3.Connection, today: str) -> dict:
    result = range_stats(conn, *month_bounds(today), today)
    return {**result, "label": month_label(today)}


def stats_payload(conn: sqlite3.Connection, today: str) -> dict:
    return {
        "streak": streaks(conn, today),
        "week": week_stats(conn, today),
        "month": month_stats(conn, today),
    }
