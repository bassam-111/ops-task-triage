"""Rule-based triage for operations tasks.

Category, priority, next action and a draft follow-up, with no external
services required. Extend the keyword maps to fit your own accounts.

Matching is whole-word/phrase based, so e.g. "account" does not match
inside "accounting". The one stem is "escalat*", covering escalate,
escalated, escalation, etc. Urgent/high terms preceded (within a few
words, in the same clause) by a negator such as "no", "not",
"nothing", "never" or "non-" do not raise the priority, and phrases
like "no rush" / "not urgent" count as Low.
"""

import re
import sys

CATEGORIES = {
    "Billing": ["invoice", "payment", "billing", "refund", "quote", "price"],
    "Vendor": ["vendor", "supplier", "delivery partner", "contractor"],
    "Delivery": ["delivery", "shipment", "dispatch", "deadline", "launch", "go-live"],
    "Client": ["client", "customer", "account"],
    "Internal": ["internal", "team", "meeting", "report", "documentation"],
}

URGENT = ["urgent", "asap", "immediately", "overdue", "chasing", "escalat"]
HIGH = ["today", "tomorrow", "blocked", "delay", "delayed", "missing",
        "error", "broken"]
LOW_PHRASES = ["next week", "when you can", "no rush", "not urgent",
               "nothing urgent", "non-urgent", "non urgent"]

_NEGATORS = {"no", "not", "nothing", "never", "non", "isn't", "aren't",
             "isnt", "arent", "don't", "dont"}
# How many words before a term a negator may sit and still negate it,
# e.g. "not at all urgent", "no longer overdue".
_NEGATION_WINDOW = 4
_WORD_RE = re.compile(r"[a-z']+")


def _keyword_pattern(keyword):
    """Regex for one keyword: whole word/phrase, optional plural.

    "escalat" is a stem and matches any word starting with it. Other
    keywords must match as whole words (a trailing plural "s"/"es" is
    allowed), so "account" matches "accounts" but not "accounting".
    """
    if keyword == "escalat":
        return re.compile(r"\bescalat\w*")
    # Allow spaces/hyphens inside a phrase to vary ("go-live"/"go live").
    parts = [re.escape(part) for part in re.split(r"[\s-]+", keyword)]
    return re.compile(r"\b" + r"[\s-]+".join(parts) + r"(?:e?s)?\b")


def _matches(text, keyword):
    return _keyword_pattern(keyword).finditer(text)


def _is_negated(text, match_start):
    """True if a negator sits just before the match in the same clause."""
    prefix = text[:match_start]
    # A clause break between negator and term breaks the negation:
    # "No, this is urgent" is still urgent.
    clause = re.split(r"[,;:!?]|\bbut\b", prefix)[-1]
    words = _WORD_RE.findall(clause)
    return any(word in _NEGATORS for word in words[-_NEGATION_WINDOW:])


def _active_and_negated(text, keywords):
    """(any non-negated match, any negated match) for a keyword list."""
    active = negated = False
    for keyword in keywords:
        for match in _matches(text, keyword):
            if _is_negated(text, match.start()):
                negated = True
            else:
                active = True
    return active, negated


def triage(text):
    if not isinstance(text, str) or not text.strip():
        raise ValueError("task text must not be empty")
    lower = text.lower()
    category = "Internal"
    for name, keywords in CATEGORIES.items():
        if any(_keyword_pattern(k).search(lower) for k in keywords):
            category = name
            break

    urgent, urgent_negated = _active_and_negated(lower, URGENT)
    high, _high_negated = _active_and_negated(lower, HIGH)
    if urgent:
        priority = "Urgent"
    elif high:
        priority = "High"
    elif urgent_negated or any(
            _keyword_pattern(p).search(lower) for p in LOW_PHRASES):
        priority = "Low"
    else:
        priority = "Normal"

    actions = {
        "Billing": "Check the invoice/payment status, then update the requester.",
        "Vendor": "Chase the vendor for a status and a firm date, then confirm back.",
        "Delivery": "Confirm the delivery date and blockers, then update the client.",
        "Client": "Acknowledge, confirm the ask, and give a next-update time.",
        "Internal": "Log it, assign an owner, and set a due date.",
    }
    draft = (
        f"Hi, thanks for flagging this. I've logged it as {priority} priority "
        f"({category}) and I'm following up now. I'll update you with the "
        f"next step shortly."
    )
    return {
        "category": category,
        "priority": priority,
        "next_action": actions[category],
        "draft_follow_up": draft,
    }


if __name__ == "__main__":
    if not " ".join(sys.argv[1:]).strip():
        print('Usage: python triage.py "<task or client message>"', file=sys.stderr)
        raise SystemExit(2)
    task = " ".join(sys.argv[1:])
    result = triage(task)
    for key, value in result.items():
        print(f"{key}: {value}")
