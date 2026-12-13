import json
import time
from datetime import date

import pytest

from triage import load_rules, main, triage


@pytest.mark.parametrize(
    ("text", "category", "priority"),
    [
        ("The client needs an urgent delivery update", "Delivery", "Urgent"),
        ("Vendor payment is overdue", "Billing", "Urgent"),
        ("The shipment is delayed and missing", "Delivery", "High"),
        ("Please prepare the internal report next week", "Internal", "Low"),
    ],
)
def test_triage_sample_data(text, category, priority):
    result = triage(text)

    assert result["category"] == category
    assert result["priority"] == priority


def test_triage_returns_expected_fields():
    result = triage("Customer asks for a refund")

    assert set(result) == {
        "category", "priority", "next_action", "draft_follow_up",
        "due_date", "due_time", "account", "reasons",
    }
    assert result["category"] == "Billing"
    assert "Billing" in result["draft_follow_up"]
    assert "Normal" in result["draft_follow_up"]


@pytest.mark.parametrize(
    ("text", "category", "priority"),
    [
        ("Ask the supplier for a firm date", "Vendor", "Normal"),
        ("Customer wants an update on their account", "Client", "Normal"),
        ("The login page is broken, fix it today", "Internal", "High"),
    ],
)
def test_triage_more_categories_and_defaults(text, category, priority):
    result = triage(text)
    assert result["category"] == category
    assert result["priority"] == priority
    assert result["next_action"]
    assert category in result["draft_follow_up"]


@pytest.mark.parametrize(
    ("text", "category", "priority"),
    [
        # Negation: a negated urgent term must not raise priority.
        ("No rush, nothing urgent here", "Internal", "Low"),
        ("No rush on this one", "Internal", "Low"),
        ("This is not urgent", "Internal", "Low"),
        ("A non-urgent internal report", "Internal", "Low"),
        ("Never urgent, just log it", "Internal", "Low"),
        # Negated high terms must not raise priority either.
        ("No delay expected and nothing is broken", "Internal", "Normal"),
        ("The report is not blocked", "Internal", "Normal"),
        # Whole-word matching: "account" must not match "accounting".
        ("Accounting summary for the team", "Internal", "Normal"),
        ("Customer wants an update on their account", "Client", "Normal"),
        ("Send the invoices to the clients", "Billing", "Normal"),
        # Genuine urgent cases still score Urgent, incl. the escalat* stem.
        ("The client needs an urgent delivery update", "Delivery", "Urgent"),
        ("Vendor invoice is overdue and the client is chasing delivery",
         "Billing", "Urgent"),
        ("Please escalate this to the vendor", "Vendor", "Urgent"),
        ("An escalation from the customer", "Client", "Urgent"),
        ("Escalated by the client this morning", "Client", "Urgent"),
        # Negation in an earlier clause does not cancel a real urgent term.
        ("No, this is urgent", "Internal", "Urgent"),
        # A negated urgent term does not mask a real high term.
        ("Not urgent, but the login page is broken", "Internal", "High"),
    ],
)
def test_triage_negation_and_whole_word_matching(text, category, priority):
    result = triage(text)
    assert result["category"] == category
    assert result["priority"] == priority


@pytest.mark.parametrize(
    ("text", "category", "priority"),
    [
        # Bug: spaced dashes and full stops did not end a clause.
        ("Payment not received - urgent", "Billing", "Urgent"),
        ("Payment not received – urgent", "Billing", "Urgent"),
        ("Nothing to report. Urgent: server is down", "Internal", "Urgent"),
        ("Not received yet.\nUrgent please", "Internal", "Urgent"),
        # Bug: "de-escalated" counted as an escalation.
        ("The issue was de-escalated by the client", "Client", "Normal"),
        # Bug: -ies plurals were missed.
        ("Deliveries are late for account B", "Delivery", "High"),
        # Bug: common urgent/high words were missing.
        ("Critical outage, production is down", "Internal", "Urgent"),
        ("Emergency: customer data leak", "Client", "Urgent"),
        ("We missed the deadline", "Delivery", "High"),
        ("Server went down overnight", "Internal", "Urgent"),
        # Bug: verb forms did not count toward a category.
        ("Please ship it tomorrow", "Delivery", "High"),
        ("Has the customer paid yet?", "Billing", "Normal"),
        # Bug: the first category with any match won; now the most matches win.
        ("Customer says their account login fails", "Client", "High"),
        # Bug: contractions like won't / can't were not negators.
        ("The vendor won't be late", "Vendor", "Normal"),
        ("We can't call this urgent", "Internal", "Low"),
        # Curly apostrophes are treated like straight ones.
        ("The vendor won’t be late", "Vendor", "Normal"),
        # "non-urgent" still negates; "urgently" still counts.
        ("Reply urgently to the client", "Client", "Urgent"),
    ],
)
def test_reported_bugs_are_fixed(text, category, priority):
    result = triage(text)
    assert (result["category"], result["priority"]) == (category, priority)


def test_large_input_is_linear_time():
    """Bug: negation checks were quadratic; 32k words took many minutes."""
    text = "urgent not " * 20000
    start = time.perf_counter()
    assert triage(text)["priority"] == "Urgent"
    assert time.perf_counter() - start < 3


def test_reasons_explain_the_result():
    result = triage("Not urgent, but the vendor invoice is overdue")
    assert result["priority"] == "Urgent"
    joined = " | ".join(result["reasons"])
    assert 'matched "overdue"' in joined
    assert 'Ignored as negated: "urgent"' in joined
    assert "Category Billing" in joined or "Category Vendor" in joined


def test_due_date_and_account_are_extracted():
    result = triage("Client asking for an update for account A, due tomorrow by 5pm",
                    today=date(2026, 12, 14))
    assert result["due_date"] == "2026-12-15"
    assert result["due_time"] == "17:00"
    assert result["account"] == "A"
    assert "due 2026-12-15 17:00" in result["draft_follow_up"]


def test_follow_up_differs_by_category_and_priority():
    billing = triage("Invoice question")["draft_follow_up"]
    internal = triage("Internal report")["draft_follow_up"]
    urgent = triage("Invoice question, urgent")["draft_follow_up"]
    assert billing != internal
    assert billing != urgent
    assert "within the hour" in urgent


def test_empty_input_is_rejected():
    for bad in ("", "   ", None):
        with pytest.raises(ValueError):
            triage(bad)


def test_custom_rules_file(tmp_path, monkeypatch):
    rules = load_rules()
    custom = dict(rules, urgent=rules["urgent"] + ["sla breach"])
    path = tmp_path / "rules.json"
    path.write_text(json.dumps(custom), encoding="utf-8")
    assert triage("SLA breach on the report")["priority"] == "Normal"
    monkeypatch.setenv("OPS_TRIAGE_RULES", str(path))
    assert triage("SLA breach on the report")["priority"] == "Urgent"


def test_invalid_rules_file_is_reported(tmp_path):
    path = tmp_path / "bad.json"
    path.write_text(json.dumps({"categories": {}}), encoding="utf-8")
    with pytest.raises(ValueError, match="missing rule keys"):
        load_rules(path)


def test_cli_text_and_json(capsys):
    assert main(["Vendor", "invoice", "overdue"]) == 0
    out = capsys.readouterr().out
    assert "priority: Urgent" in out and "why: " in out

    assert main(["--json", "Vendor invoice overdue"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["priority"] == "Urgent"


def test_cli_rejects_empty_input(capsys):
    assert main([]) == 2
    assert "error" in capsys.readouterr().err


def test_cli_batch(tmp_path, capsys):
    path = tmp_path / "tasks.csv"
    path.write_text("task,owner\nNo rush on the report,ann\nInvoice overdue,bob\n",
                    encoding="utf-8")
    assert main(["--batch", str(path), "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert [r["priority"] for r in rows] == ["Urgent", "Low"]

    assert main(["--batch", str(path), "--csv"]) == 0
    assert capsys.readouterr().out.startswith("task,priority,category")
