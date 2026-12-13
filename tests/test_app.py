import io
import re

import pytest

from app import create_app


@pytest.fixture
def app(tmp_path):
    return create_app({"DATABASE": str(tmp_path / "tasks.db"), "TESTING": True})


@pytest.fixture
def client(app):
    return app.test_client()


def token(client, path="/"):
    html = client.get(path).get_data(as_text=True)
    return re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)


def post(client, path, data, **kwargs):
    return client.post(path, data={**data, "csrf_token": token(client)}, **kwargs)


def test_web_ui_get_and_post(client):
    assert client.get("/").status_code == 200
    resp = post(client, "/", {
        "task": "Vendor invoice is overdue and the client is chasing delivery"})
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert "Billing" in html and "Urgent" in html
    # The submitted text stays in the form.
    assert "Vendor invoice is overdue and the client is chasing delivery</textarea>" in html
    assert "Why this result?" in html


def test_web_empty_submission_is_400_not_a_result(client):
    assert post(client, "/", {"task": "  "}).status_code == 400
    assert post(client, "/", {"task": "urgent client invoice"}).status_code == 200


def test_web_rejects_huge_input(client):
    assert post(client, "/", {"task": "urgent " * 1000}).status_code == 400
    resp = post(client, "/", {"task": "x" * (2 * 1024 * 1024)})
    assert resp.status_code == 413


def test_csrf_token_is_required(client):
    assert client.post("/", data={"task": "invoice"}).status_code == 400
    assert client.post("/", data={"task": "invoice", "csrf_token": "wrong"}).status_code == 400


def test_api_single_and_batch(client):
    resp = client.post("/api/triage", json={"task": "Vendor invoice overdue"})
    assert resp.status_code == 200
    assert resp.get_json()["priority"] == "Urgent"

    resp = client.post("/api/triage", json={"tasks": ["no rush", "server is down"]})
    results = resp.get_json()["results"]
    assert [r["priority"] for r in results] == ["Urgent", "Low"]


@pytest.mark.parametrize(
    "body",
    [{"task": ""}, {"task": 5}, {"tasks": []}, {"tasks": ["ok", ""]}, ["not", "a dict"],
     {"task": "x" * 6000}],
)
def test_api_bad_input(client, body):
    resp = client.post("/api/triage", json=body)
    assert resp.status_code == 400
    assert "error" in resp.get_json()


def test_api_requires_json(client):
    assert client.post("/api/triage", data={"task": "invoice"}).status_code == 415


def test_api_save(client):
    task_id = client.post("/api/triage", json={"task": "Invoice", "save": True}).get_json()["id"]
    assert client.get(f"/tasks/{task_id}").status_code == 200


def test_batch_page_lines_csv_upload_and_export(client):
    resp = post(client, "/batch", {"tasks": "No rush on the report\nInvoice overdue"})
    table = resp.get_data(as_text=True).split("<table>", 1)[1]
    assert resp.status_code == 200
    assert table.index("Invoice overdue") < table.index("No rush on the report")

    upload = (io.BytesIO(b"task\nServer is down\n"), "tasks.csv")
    resp = post(client, "/batch", {"file": upload}, content_type="multipart/form-data")
    assert "Server is down" in resp.get_data(as_text=True)

    resp = post(client, "/batch", {"tasks": "Invoice overdue", "format": "csv"})
    assert resp.mimetype == "text/csv"
    assert resp.get_data(as_text=True).startswith("task,priority,category")

    assert post(client, "/batch", {"tasks": " \n "}).status_code == 400


def test_save_list_update_and_history(client):
    html = post(client, "/", {"task": "Invoice overdue for account Acme", "save": "1"}) \
        .get_data(as_text=True)
    task_id = int(re.search(r"task #(\d+)", html).group(1))

    listing = client.get("/tasks").get_data(as_text=True)
    assert "Invoice overdue for account Acme" in listing

    resp = post(client, f"/tasks/{task_id}", {"status": "done", "owner": "Ali"})
    assert resp.status_code == 302
    detail = client.get(f"/tasks/{task_id}").get_data(as_text=True)
    assert "status: open → done" in detail and "owner: — → Ali" in detail

    assert "Invoice overdue for account Acme" not in client.get("/tasks").get_data(as_text=True)
    assert "Invoice overdue" in client.get("/tasks?status=done").get_data(as_text=True)
    assert post(client, f"/tasks/{task_id}", {"status": "bogus"}).status_code == 400
    assert post(client, "/tasks/999", {"status": "done"}).status_code == 404
    assert client.get("/tasks/999").status_code == 404


def test_module_level_app_still_importable():
    from app import app as flask_app
    assert flask_app.test_client().get("/").status_code == 200
