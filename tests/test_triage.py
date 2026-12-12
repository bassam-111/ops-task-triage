import pytest

from triage import triage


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


def test_triage_returns_expected_follow_up_fields():
    result = triage("Customer asks for a refund")

    assert set(result) == {
        "category",
        "priority",
        "next_action",
        "draft_follow_up",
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


def test_web_ui_get_and_post():
    from app import app as flask_app
    client = flask_app.test_client()
    assert client.get("/").status_code == 200
    resp = client.post("/", data={
        "task": "Vendor invoice is overdue and the client is chasing delivery"})
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert "Billing" in html and "Urgent" in html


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


def test_empty_input_is_rejected():
    import pytest
    for bad in ("", "   ", None):
        with pytest.raises(ValueError):
            triage(bad)


def test_web_empty_submission_is_400_not_a_result():
    import app as web
    client = web.app.test_client()
    assert client.post("/", data={"task": "  "}).status_code == 400
    assert client.post("/", data={"task": "urgent client invoice"}).status_code == 200
