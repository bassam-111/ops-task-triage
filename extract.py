"""Pull a due date/time and an account name out of free-text tasks.

Everything is relative to ``today`` so results are testable. When several
dates are mentioned the earliest one is used, since that is the one that
must not be missed.
"""

from __future__ import annotations

import re
from datetime import date, timedelta

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday",
            "saturday", "sunday"]
MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep",
          "oct", "nov", "dec"]

_MONTH = (r"(january|february|march|april|may|june|july|august|september|"
          r"october|november|december|jan|feb|mar|apr|jun|jul|aug|sept|sep|"
          r"oct|nov|dec)\b\.?")
_WEEKDAY = r"(monday|tuesday|wednesday|thursday|friday|saturday|sunday|" \
           r"mon|tue|tues|wed|thu|thur|thurs|fri|sat|sun)\b"

_ISO_RE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_MONTH_DAY_RE = re.compile(r"\b" + _MONTH + r"\s+(\d{1,2})(?:st|nd|rd|th)?\b(?:,?\s+(\d{4}))?")
_DAY_MONTH_RE = re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(?:of\s+)?" + _MONTH
                           + r"(?:\s+(\d{4}))?")
_IN_N_RE = re.compile(r"\bin\s+(\d{1,3}|a|one|two|three)\s+(day|week)s?\b")
_NEXT_WEEKDAY_RE = re.compile(r"\bnext\s+" + _WEEKDAY)
_WEEKDAY_RE = re.compile(r"\b(?:by|on|due|this|before|until|till)\s+" + _WEEKDAY)
_TIME_RE = re.compile(r"\b(?:by|at|before|until)\s+(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b"
                      r"|\b(?:by|at|before|until)\s+(\d{1,2}):(\d{2})\b")
_ACCOUNT_RE = re.compile(
    r"\b(?i:account|client|customer)\s+([A-Z0-9][A-Za-z0-9&._-]*(?:\s+(?:Ltd|Inc|LLC|Co|Corp)\b\.?)?)")

_WORD_NUMBERS = {"a": 1, "one": 1, "two": 2, "three": 3}
# Words that follow "client"/"customer" at a sentence start but are not names.
_NOT_NAMES = {"I", "The", "We", "It", "This", "That", "Is", "Has", "Was"}


def extract_due(text: str, today: date) -> tuple[date | None, str | None]:
    """(earliest due date mentioned, "HH:MM" time or None)."""
    lower = text.lower()
    found: list[date] = []

    if re.search(r"\b(today|tonight|eod|end of (the )?day|asap)\b", lower):
        found.append(today)
    if re.search(r"\btomorrow\b", lower):
        found.append(today + timedelta(days=1))
    if re.search(r"\bnext week\b", lower):
        found.append(today + timedelta(days=7 - today.weekday()))  # next Monday
    for m in _IN_N_RE.finditer(lower):
        n = _WORD_NUMBERS.get(m.group(1)) or int(m.group(1))
        found.append(today + timedelta(days=n * (7 if m.group(2) == "week" else 1)))

    next_spans = []
    for m in _NEXT_WEEKDAY_RE.finditer(lower):
        next_spans.append(m.span())
        found.append(_upcoming(today, _weekday_index(m.group(1)), allow_today=False))
    for m in _WEEKDAY_RE.finditer(lower):
        if not any(s <= m.start() < e for s, e in next_spans):
            found.append(_upcoming(today, _weekday_index(m.group(1)), allow_today=True))

    for m in _ISO_RE.finditer(lower):
        _add_date(found, int(m.group(1)), int(m.group(2)), int(m.group(3)))
    for m in _MONTH_DAY_RE.finditer(lower):
        _add_month_day(found, today, m.group(1), m.group(2), m.group(3))
    for m in _DAY_MONTH_RE.finditer(lower):
        _add_month_day(found, today, m.group(2), m.group(1), m.group(3))

    due_time = _extract_time(lower)
    if due_time and not found:
        found.append(today)  # "by 5pm" with no date means today
    return (min(found) if found else None), due_time


def extract_account(text: str) -> str | None:
    """Account/client name written as "account Acme", "client B", etc."""
    for m in _ACCOUNT_RE.finditer(text):
        name = m.group(1).rstrip(".,")
        if name not in _NOT_NAMES:
            return name
    return None


def _weekday_index(word: str) -> int:
    return next(i for i, name in enumerate(WEEKDAYS) if name.startswith(word[:3]))


def _upcoming(today: date, weekday: int, allow_today: bool) -> date:
    days = (weekday - today.weekday()) % 7
    if days == 0 and not allow_today:
        days = 7
    return today + timedelta(days=days)


def _add_date(found, year, month, day):
    try:
        found.append(date(year, month, day))
    except ValueError:
        pass  # e.g. "Feb 30": not a date, ignore it


def _add_month_day(found, today, month_word, day, year):
    month = MONTHS.index(month_word[:3]) + 1
    if year:
        _add_date(found, int(year), month, int(day))
        return
    candidate = []
    _add_date(candidate, today.year, month, int(day))
    if not candidate:
        return
    # No year given: a date more than ~6 months back means next year
    # ("Jan 5" written in December), a recent one stays (e.g. overdue).
    if (today - candidate[0]).days > 183:
        _add_date(found, today.year + 1, month, int(day))
    else:
        found.append(candidate[0])


def _extract_time(lower: str) -> str | None:
    m = _TIME_RE.search(lower)
    if not m:
        return None
    if m.group(1):
        hour, minute = int(m.group(1)), int(m.group(2) or 0)
        if hour > 12 or minute > 59:
            return None
        hour = hour % 12 + (12 if m.group(3) == "pm" else 0)
    else:
        hour, minute = int(m.group(4)), int(m.group(5))
        if hour > 23 or minute > 59:
            return None
    return f"{hour:02d}:{minute:02d}"
