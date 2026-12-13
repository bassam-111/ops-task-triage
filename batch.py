"""Triage many tasks at once: parse pasted lines or a CSV, export CSV."""

from __future__ import annotations

import csv
import io

from triage import priority_rank, triage

MAX_BATCH = 500
CSV_FIELDS = ["task", "priority", "category", "due_date", "due_time",
              "account", "next_action", "draft_follow_up"]
_HEADER_NAMES = {"task", "tasks", "text", "message", "description", "request"}


def parse_tasks(raw: str, filename: str = "") -> list[str]:
    """Tasks from a CSV (``task`` column, else the first) or one per line."""
    raw = raw.lstrip("﻿")
    if filename.lower().endswith(".csv"):
        rows = [row for row in csv.reader(io.StringIO(raw)) if any(c.strip() for c in row)]
        if not rows:
            return []
        header = [cell.strip().lower() for cell in rows[0]]
        column = next((i for i, name in enumerate(header) if name in _HEADER_NAMES), None)
        if column is None:
            column, body = 0, rows
        else:
            body = rows[1:]
        tasks = [row[column] for row in body if column < len(row)]
    else:
        tasks = raw.splitlines()
    return [task.strip() for task in tasks if task.strip()]


def triage_many(tasks: list[str]) -> list[dict]:
    """Triage each task; results sorted Urgent first, then by due date."""
    if len(tasks) > MAX_BATCH:
        raise ValueError(f"too many tasks: {len(tasks)} (limit {MAX_BATCH})")
    results = [{"task": task, **triage(task)} for task in tasks]
    results.sort(key=lambda r: (priority_rank(r["priority"]), r["due_date"] or "9999"))
    return results


def results_to_csv(results: list[dict]) -> str:
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=CSV_FIELDS, extrasaction="ignore",
                            lineterminator="\n")
    writer.writeheader()
    for row in results:
        writer.writerow({key: _safe_cell(row.get(key)) for key in CSV_FIELDS})
    return out.getvalue()


def _safe_cell(value):
    """Stop spreadsheet formula injection (cells starting with = + - @)."""
    if value is None:
        return ""
    value = str(value)
    return "'" + value if value[:1] in ("=", "+", "-", "@", "\t", "\r") else value
