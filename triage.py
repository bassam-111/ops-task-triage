"""Rule-based triage for operations tasks.

Category, priority, next action, a draft follow-up, an extracted due
date/account, and the reasons behind each decision, with no external
services required. The keyword lists live in ``rules.json``; point the
``OPS_TRIAGE_RULES`` environment variable at your own copy to tune them.

Matching rules:

* Keywords match whole words/phrases, plurals included ("invoice" matches
  "invoices", "delivery" matches "deliveries"), so "account" does not
  match inside "accounting". A trailing ``*`` makes a stem ("escalat*").
  A word prefixed with "de-" does not count ("de-escalated" is not an
  escalation).
* Every category's matches are counted; the most matches wins and the
  order in ``rules.json`` breaks ties.
* An urgent/high term preceded (within a few words, in the same clause)
  by a negator such as "no", "not", "never", "won't" or "non-" does not
  raise the priority. Clauses end at , ; : ! ? . new lines, spaced
  dashes (" - ") and words like "but"/"however".
"""

from __future__ import annotations

import argparse
import bisect
import json
import os
import re
import sys
from datetime import date
from functools import lru_cache
from pathlib import Path

from extract import extract_account, extract_due

PRIORITIES = ["Urgent", "High", "Normal", "Low"]
DEFAULT_RULES_PATH = Path(__file__).with_name("rules.json")

_WORD_RE = re.compile(r"[a-z0-9']+")
_CLAUSE_BREAK_RE = re.compile(
    r"[,;:!?\n]|\.(?:\s|$)|\s[-–—]+\s"
    r"|\b(?:but|however|although|though)\b"
)


# --------------------------------------------------------------------------
# Rules
# --------------------------------------------------------------------------

def load_rules(path: str | os.PathLike | None = None) -> dict:
    """Load triage rules from JSON (``OPS_TRIAGE_RULES`` or the default)."""
    path = path or os.environ.get("OPS_TRIAGE_RULES") or DEFAULT_RULES_PATH
    return _load_rules_cached(str(Path(path).resolve()))


@lru_cache(maxsize=8)
def _load_rules_cached(path: str) -> dict:
    with open(path, encoding="utf-8") as fh:
        rules = json.load(fh)
    _validate_rules(rules, path)
    return rules


def _validate_rules(rules: dict, path: str) -> None:
    required = ["categories", "default_category", "urgent", "high",
                "low_phrases", "negators", "next_actions", "follow_ups",
                "priority_lines"]
    missing = [key for key in required if key not in rules]
    if missing:
        raise ValueError(f"{path}: missing rule keys: {', '.join(missing)}")
    names = list(rules["categories"]) + [rules["default_category"]]
    for key in ("next_actions", "follow_ups"):
        absent = [n for n in names if n not in rules[key]]
        if absent:
            raise ValueError(f"{path}: {key} has no entry for {', '.join(absent)}")
    absent = [p for p in PRIORITIES if p not in rules["priority_lines"]]
    if absent:
        raise ValueError(f"{path}: priority_lines has no entry for {', '.join(absent)}")


# --------------------------------------------------------------------------
# Matching
# --------------------------------------------------------------------------

@lru_cache(maxsize=512)
def _keyword_pattern(keyword: str) -> re.Pattern:
    """Regex for one keyword: whole word/phrase, plural, or ``stem*``."""
    keyword = keyword.lower().strip()
    stem = keyword.endswith("*")
    keyword = keyword.rstrip("*")
    # Allow spaces/hyphens inside a phrase to vary ("go-live"/"go live").
    parts = [re.escape(part) for part in re.split(r"[\s-]+", keyword)]
    body = r"[\s-]+".join(parts)
    if stem:
        tail = r"\w*"
    elif re.search(r"[^aeiou]y$", keyword):
        body = body[:-1]
        tail = r"(?:y|ies)\b"            # delivery / deliveries
    else:
        tail = r"(?:e?s)?\b"             # invoice(s), dispatch(es)
    # Not inside a word, and not a "de-" form ("de-escalated").
    return re.compile(r"(?<!\w)(?<!\bde-)" + body + tail)


class _Text:
    """Lower-cased text with word positions and clause breaks, computed once.

    Negation checks are then O(log n) per match instead of rescanning the
    prefix of the text for every match (which was quadratic).
    """

    def __init__(self, text: str):
        self.lower = text.lower().replace("’", "'")
        words = list(_WORD_RE.finditer(self.lower))
        self.word_starts = [m.start() for m in words]
        self.words = [m.group() for m in words]
        self.breaks = [m.end() for m in _CLAUSE_BREAK_RE.finditer(self.lower)]

    def is_negated(self, pos: int, negators: frozenset, window: int) -> bool:
        """True if a negator sits just before ``pos`` in the same clause."""
        i = bisect.bisect_right(self.breaks, pos)
        clause_start = self.breaks[i - 1] if i else 0
        end = bisect.bisect_left(self.word_starts, pos)
        start = max(end - window, bisect.bisect_left(self.word_starts, clause_start))
        return any(self.words[j] in negators for j in range(start, end))


def _scan(text: _Text, keywords, negators=frozenset(), window=0):
    """(active matches, negated matches) as lists of matched strings."""
    active, negated = [], []
    for keyword in keywords:
        for match in _keyword_pattern(keyword).finditer(text.lower):
            if negators and text.is_negated(match.start(), negators, window):
                negated.append(match.group())
            else:
                active.append(match.group())
    return active, negated


def _unique(items):
    return list(dict.fromkeys(items))


# --------------------------------------------------------------------------
# Triage
# --------------------------------------------------------------------------

def triage(text: str, rules: dict | None = None, today: date | None = None) -> dict:
    """Triage one task. Raises ValueError for empty input."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError("task text must not be empty")
    rules = rules or load_rules()
    today = today or date.today()
    doc = _Text(text)

    # Category: most keyword matches wins, rules order breaks ties.
    category, best, category_hits = rules["default_category"], 0, []
    for name, keywords in rules["categories"].items():
        hits, _ = _scan(doc, keywords)
        if len(hits) > best:
            category, best, category_hits = name, len(hits), hits

    negators = frozenset(rules["negators"])
    window = int(rules.get("negation_window", 4))
    urgent, urgent_negated = _scan(doc, rules["urgent"], negators, window)
    high, high_negated = _scan(doc, rules["high"], negators, window)
    low, _ = _scan(doc, rules["low_phrases"])

    if urgent:
        priority, priority_hits = "Urgent", urgent
    elif high:
        priority, priority_hits = "High", high
    elif low or urgent_negated:
        priority, priority_hits = "Low", low or urgent_negated
    else:
        priority, priority_hits = "Normal", []

    due_date, due_time = extract_due(text, today)
    account = extract_account(text)

    reasons = []
    if category_hits:
        reasons.append(f"Category {category}: matched {_quote(category_hits)}")
    else:
        reasons.append(f"Category {category}: no category keywords, used the default")
    if priority_hits:
        reasons.append(f"Priority {priority}: matched {_quote(priority_hits)}")
    else:
        reasons.append(f"Priority {priority}: no urgency words found")
    ignored = urgent_negated + high_negated
    if ignored:
        reasons.append(f"Ignored as negated: {_quote(ignored)}")

    return {
        "category": category,
        "priority": priority,
        "next_action": rules["next_actions"][category],
        "draft_follow_up": _draft(rules, category, priority, due_date, due_time),
        "due_date": due_date.isoformat() if due_date else None,
        "due_time": due_time,
        "account": account,
        "reasons": reasons,
    }


def _quote(items) -> str:
    return ", ".join(f'"{item}"' for item in _unique(items))


def _draft(rules, category, priority, due_date, due_time) -> str:
    due_note = ""
    if due_date:
        due_note = f", due {due_date.isoformat()}" + (f" {due_time}" if due_time else "")
    values = {"category": category, "priority": priority, "due_note": due_note,
              "priority_line": rules["priority_lines"][priority]}
    body = rules["follow_ups"][category].format(**values)
    suffix = rules.get("follow_up_suffix", "").format(**values)
    return f"{body} {suffix}".strip()


def priority_rank(priority: str) -> int:
    """Sort key: Urgent first, Low last."""
    return PRIORITIES.index(priority) if priority in PRIORITIES else len(PRIORITIES)


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Triage an operations task or client message.")
    parser.add_argument("text", nargs="*", help="the task or message to triage")
    parser.add_argument("--json", action="store_true", help="print JSON")
    parser.add_argument("--batch", metavar="FILE",
                        help="triage every task in FILE (.csv, or one per line; - for stdin)")
    parser.add_argument("--csv", action="store_true",
                        help="with --batch: print the results as CSV")
    args = parser.parse_args(argv)

    if args.batch:
        from batch import parse_tasks, results_to_csv, triage_many
        if args.batch == "-":
            raw, filename = sys.stdin.read(), "stdin.txt"
        else:
            raw, filename = Path(args.batch).read_text(encoding="utf-8-sig"), args.batch
        results = triage_many(parse_tasks(raw, filename))
        if args.csv:
            sys.stdout.write(results_to_csv(results))
        elif args.json:
            print(json.dumps(results, indent=2))
        else:
            for row in results:
                print(f"{row['priority']:<7} {row['category']:<9} {row['task']}")
        return 0

    task = " ".join(args.text)
    if not task.strip():
        parser.print_usage(sys.stderr)
        print('error: give a task, e.g. python triage.py "Client invoice overdue"',
              file=sys.stderr)
        return 2
    result = triage(task)
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        for key, value in result.items():
            if key == "reasons":
                for reason in value:
                    print(f"why: {reason}")
            elif value is not None:
                print(f"{key}: {value}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
