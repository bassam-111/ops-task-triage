"""SQLite storage for triaged tasks, with status/owner history.

Groundwork for SLA timers: every task keeps its due date and status, and
every status/owner change is recorded in ``task_events``.
"""

from __future__ import annotations

import sqlite3
from datetime import date, datetime, timezone
from pathlib import Path

STATUSES = ["open", "in_progress", "waiting", "done"]

SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    text TEXT NOT NULL,
    category TEXT NOT NULL,
    priority TEXT NOT NULL,
    next_action TEXT NOT NULL,
    draft_follow_up TEXT NOT NULL,
    due_date TEXT,
    due_time TEXT,
    account TEXT,
    status TEXT NOT NULL DEFAULT 'open',
    owner TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS task_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    at TEXT NOT NULL,
    field TEXT NOT NULL,
    old_value TEXT,
    new_value TEXT
);
CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status);
CREATE INDEX IF NOT EXISTS idx_events_task ON task_events(task_id);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect(path: str | Path) -> sqlite3.Connection:
    path = Path(path)
    if str(path) != ":memory:":
        path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA)
    return conn


def add_task(conn, text: str, result: dict) -> int:
    now = _now()
    cur = conn.execute(
        """INSERT INTO tasks (text, category, priority, next_action, draft_follow_up,
                              due_date, due_time, account, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (text, result["category"], result["priority"], result["next_action"],
         result["draft_follow_up"], result.get("due_date"), result.get("due_time"),
         result.get("account"), now, now))
    task_id = cur.lastrowid
    conn.execute("INSERT INTO task_events (task_id, at, field, old_value, new_value) "
                 "VALUES (?, ?, 'created', NULL, 'open')", (task_id, now))
    conn.commit()
    return task_id


def get_task(conn, task_id: int) -> dict | None:
    row = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
    return _with_overdue(dict(row)) if row else None


def list_tasks(conn, status: str | None = None) -> list[dict]:
    sql = "SELECT * FROM tasks"
    args: tuple = ()
    if status == "active":
        sql += " WHERE status != 'done'"
    elif status:
        sql += " WHERE status = ?"
        args = (status,)
    sql += (" ORDER BY CASE priority WHEN 'Urgent' THEN 0 WHEN 'High' THEN 1"
            " WHEN 'Normal' THEN 2 ELSE 3 END, due_date IS NULL, due_date, id")
    return [_with_overdue(dict(row)) for row in conn.execute(sql, args)]


def update_task(conn, task_id: int, status: str | None = None,
                owner: str | None = None) -> bool:
    """Change status and/or owner, recording each change. False if no task."""
    task = get_task(conn, task_id)
    if task is None:
        return False
    if status is not None and status not in STATUSES:
        raise ValueError(f"unknown status: {status}")
    now = _now()
    changes = {}
    if status is not None and status != task["status"]:
        changes["status"] = status
    if owner is not None:
        owner = owner.strip() or None
        if owner != task["owner"]:
            changes["owner"] = owner
    for field, value in changes.items():
        conn.execute(f"UPDATE tasks SET {field} = ?, updated_at = ? WHERE id = ?",
                     (value, now, task_id))
        conn.execute("INSERT INTO task_events (task_id, at, field, old_value, new_value) "
                     "VALUES (?, ?, ?, ?, ?)", (task_id, now, field, task[field], value))
    conn.commit()
    return True


def task_history(conn, task_id: int) -> list[dict]:
    rows = conn.execute("SELECT * FROM task_events WHERE task_id = ? ORDER BY id",
                        (task_id,))
    return [dict(row) for row in rows]


def _with_overdue(task: dict, today: date | None = None) -> dict:
    today = today or date.today()
    task["overdue"] = bool(task["due_date"] and task["status"] != "done"
                           and task["due_date"] < today.isoformat())
    return task
