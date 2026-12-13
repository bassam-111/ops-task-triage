from datetime import date, timedelta

import pytest

import store
from batch import MAX_BATCH, parse_tasks, results_to_csv, triage_many
from triage import triage


def test_parse_lines_and_csv():
    assert parse_tasks("one\n\n  two  \n") == ["one", "two"]
    assert parse_tasks("id,Task\n1,first\n2,second\n", "x.csv") == ["first", "second"]
    # No recognised header: the first column is used, every row kept.
    assert parse_tasks("first,a\nsecond,b\n", "x.csv") == ["first", "second"]
    assert parse_tasks("﻿task\nwith bom\n", "x.CSV") == ["with bom"]


def test_triage_many_sorts_by_priority_then_due_date():
    rows = triage_many(["Report next week", "Invoice due tomorrow",
                        "Invoice overdue", "Invoice due today"])
    assert [r["priority"] for r in rows] == ["Urgent", "High", "High", "Low"]
    assert rows[1]["task"] == "Invoice due today"


def test_triage_many_limit():
    with pytest.raises(ValueError):
        triage_many(["x"] * (MAX_BATCH + 1))


def test_csv_export_blocks_formula_injection():
    out = results_to_csv(triage_many(["=HYPERLINK(\"http://x\") invoice"]))
    assert "\n\"'=HYPERLINK" in out


@pytest.fixture
def conn():
    connection = store.connect(":memory:")
    yield connection
    connection.close()


def test_store_add_update_and_history(conn):
    task_id = store.add_task(conn, "Invoice overdue", triage("Invoice overdue"))
    assert store.get_task(conn, task_id)["status"] == "open"

    assert store.update_task(conn, task_id, status="in_progress", owner="Sara")
    assert store.update_task(conn, task_id, owner="Sara")  # no change, no event
    task = store.get_task(conn, task_id)
    assert (task["status"], task["owner"]) == ("in_progress", "Sara")
    fields = [e["field"] for e in store.task_history(conn, task_id)]
    assert fields == ["created", "status", "owner"]

    assert not store.update_task(conn, 999, status="done")
    with pytest.raises(ValueError):
        store.update_task(conn, task_id, status="bogus")


def test_store_list_filters_sorts_and_flags_overdue(conn):
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    late = dict(triage("Report"), due_date=yesterday)
    store.add_task(conn, "Report", late)
    urgent_id = store.add_task(conn, "Urgent invoice", triage("Urgent invoice"))
    rows = store.list_tasks(conn, "active")
    assert rows[0]["id"] == urgent_id
    assert rows[1]["overdue"] is True

    store.update_task(conn, rows[1]["id"], status="done")
    assert len(store.list_tasks(conn, "active")) == 1
    assert store.list_tasks(conn, "done")[0]["overdue"] is False
    assert len(store.list_tasks(conn)) == 2
