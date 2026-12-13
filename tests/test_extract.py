from datetime import date

import pytest

from extract import extract_account, extract_due

MONDAY = date(2026, 12, 14)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Need this today", "2026-12-14"),
        ("By end of day please", "2026-12-14"),
        ("Due tomorrow", "2026-12-15"),
        ("Sometime next week", "2026-12-21"),
        ("Done in 3 days", "2026-12-17"),
        ("Back in two weeks", "2026-12-28"),
        ("Send it by Friday", "2026-12-18"),
        ("Call on Monday", "2026-12-14"),
        ("Call next Monday", "2026-12-21"),
        ("Deadline 2026-12-20", "2026-12-20"),
        ("Due Dec 20", "2026-12-20"),
        ("Due 20th December", "2026-12-20"),
        ("Due January 5", "2027-01-05"),
        ("It was due Dec 1, now overdue", "2026-12-01"),
        ("Due Feb 30", None),
        ("We decided 5 options", None),
        ("No date here", None),
        # The earliest date mentioned wins.
        ("Draft by Friday, final by Dec 31", "2026-12-18"),
    ],
)
def test_extract_due_date(text, expected):
    due, _ = extract_due(text, MONDAY)
    assert (due.isoformat() if due else None) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Send it by 5pm", "17:00"),
        ("Call at 9:30 am", "09:30"),
        ("Before 12am", "00:00"),
        ("By 14:45", "14:45"),
        ("By 25:00", None),
        ("No time", None),
    ],
)
def test_extract_due_time(text, expected):
    due, due_time = extract_due(text, MONDAY)
    assert due_time == expected
    # A time with no date means today.
    assert due == (MONDAY if expected else None)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Update for account A", "A"),
        ("Client Acme Ltd wants a call", "Acme Ltd"),
        ("Customer B2B-7 is chasing", "B2B-7"),
        ("The client is chasing", None),
        ("Client I spoke to", None),
    ],
)
def test_extract_account(text, expected):
    assert extract_account(text) == expected
