"""Flask web UI and JSON API for Ops Task Triage."""

from __future__ import annotations

import os
import secrets
from pathlib import Path

from flask import (
    Flask,
    Response,
    abort,
    current_app,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.exceptions import RequestEntityTooLarge

import store
from batch import MAX_BATCH, parse_tasks, results_to_csv, triage_many
from triage import triage

MAX_TASK_CHARS = 5000


def create_app(config: dict | None = None) -> Flask:
    app = Flask(__name__)
    app.config.update(
        SECRET_KEY=os.environ.get("OPS_TRIAGE_SECRET_KEY"),
        DATABASE=os.environ.get("OPS_TRIAGE_DB")
        or str(Path(app.instance_path) / "tasks.db"),
        # One request may not exceed 1 MB (a batch CSV upload included).
        MAX_CONTENT_LENGTH=1024 * 1024,
        MAX_FORM_MEMORY_SIZE=1024 * 1024,
        MAX_TASK_CHARS=MAX_TASK_CHARS,
        CSRF_ENABLED=True,
    )
    if config:
        app.config.update(config)
    if not app.config["SECRET_KEY"]:
        app.config["SECRET_KEY"] = _stored_secret_key(app.config["DATABASE"])

    _register_hooks(app)
    _register_routes(app)
    return app


# --------------------------------------------------------------------------
# Database, CSRF, errors
# --------------------------------------------------------------------------

def _stored_secret_key(database: str) -> str:
    """A random key kept beside the database, so every worker and restart
    shares it (set OPS_TRIAGE_SECRET_KEY to choose your own)."""
    if database == ":memory:":
        return secrets.token_hex(32)
    path = Path(database).parent / "secret_key"
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with open(path, "x", encoding="utf-8") as fh:
            fh.write(secrets.token_hex(32))
    except FileExistsError:
        pass
    return path.read_text(encoding="utf-8").strip()


def get_db():
    if "db" not in g:
        g.db = store.connect(current_app.config["DATABASE"])
    return g.db


def _csrf_token() -> str:
    if "csrf" not in session:
        session["csrf"] = secrets.token_urlsafe(32)
    return session["csrf"]


def _register_hooks(app: Flask) -> None:
    app.jinja_env.globals["csrf_token"] = _csrf_token
    app.jinja_env.globals["statuses"] = store.STATUSES

    @app.teardown_appcontext
    def close_db(_exc):
        db = g.pop("db", None)
        if db is not None:
            db.close()

    @app.before_request
    def check_csrf():
        if request.method != "POST" or not app.config["CSRF_ENABLED"]:
            return None
        if request.path.startswith("/api/"):
            # Browsers cannot send a cross-site JSON body without a CORS
            # preflight, so requiring JSON protects the API.
            if not request.is_json:
                return jsonify(error="send JSON with Content-Type: application/json"), 415
            return None
        sent = request.form.get("csrf_token", "")
        if not sent or not secrets.compare_digest(sent, session.get("csrf", "")):
            abort(400, "The form expired. Reload the page and try again.")
        return None

    @app.errorhandler(RequestEntityTooLarge)
    def too_large(_exc):
        message = "That request is too large (limit 1 MB)."
        if request.path.startswith("/api/"):
            return jsonify(error=message), 413
        return render_template("index.html", error=message, text=""), 413


def _check_task(text) -> str | None:
    """Error message for a task that cannot be triaged, else None."""
    if not isinstance(text, str) or not text.strip():
        return "Please paste a task or client message first."
    limit = current_app.config["MAX_TASK_CHARS"]
    if len(text) > limit:
        return f"That task is too long ({len(text)} characters, limit {limit})."
    return None


# --------------------------------------------------------------------------
# Routes
# --------------------------------------------------------------------------

def _register_routes(app: Flask) -> None:

    @app.route("/", methods=["GET", "POST"])
    def index():
        result = error = saved_id = None
        text = ""
        if request.method == "POST":
            text = request.form.get("task", "")
            error = _check_task(text)
            if not error:
                result = triage(text)
                if request.form.get("save"):
                    saved_id = store.add_task(get_db(), text.strip(), result)
        status = 400 if error else 200
        return render_template("index.html", result=result, error=error,
                               text=text, saved_id=saved_id), status

    @app.post("/api/triage")
    def api_triage():
        """JSON API: {"task": "..."} or {"tasks": [...]}, optional "save": true."""
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify(error='send a JSON object: {"task": "..."}'), 400
        save = data.get("save") is True
        if "tasks" in data:
            tasks = data["tasks"]
            if not isinstance(tasks, list) or not tasks:
                return jsonify(error='"tasks" must be a non-empty list'), 400
            if len(tasks) > MAX_BATCH:
                return jsonify(error=f"too many tasks (limit {MAX_BATCH})"), 400
            for i, task in enumerate(tasks):
                error = _check_task(task)
                if error:
                    return jsonify(error=f"tasks[{i}]: {error}"), 400
            results = triage_many([t.strip() for t in tasks])
            if save:
                for row in results:
                    row["id"] = store.add_task(get_db(), row["task"], row)
            return jsonify(results=results)
        error = _check_task(data.get("task"))
        if error:
            return jsonify(error=error), 400
        result = triage(data["task"])
        if save:
            result["id"] = store.add_task(get_db(), data["task"].strip(), result)
        return jsonify(result)

    @app.route("/batch", methods=["GET", "POST"])
    def batch():
        results = error = None
        raw = ""
        if request.method == "POST":
            upload = request.files.get("file")
            if upload and upload.filename:
                try:
                    tasks = parse_tasks(upload.read().decode("utf-8-sig"), upload.filename)
                except UnicodeDecodeError:
                    tasks, error = [], "The file must be UTF-8 text or CSV."
            else:
                raw = request.form.get("tasks", "")
                tasks = parse_tasks(raw)
            if not error:
                error = _check_batch(tasks)
            if not error:
                results = triage_many(tasks)
                if request.form.get("format") == "csv":
                    return Response(
                        results_to_csv(results), mimetype="text/csv",
                        headers={"Content-Disposition":
                                 "attachment; filename=triage-results.csv"})
                if request.form.get("save"):
                    for row in results:
                        row["id"] = store.add_task(get_db(), row["task"], row)
                raw = "\n".join(tasks)
        return render_template("batch.html", results=results, error=error, raw=raw,
                               limit=MAX_BATCH), (400 if error else 200)

    @app.get("/tasks")
    def tasks():
        status = request.args.get("status", "active")
        if status not in (*store.STATUSES, "active", "all"):
            status = "active"
        rows = store.list_tasks(get_db(), None if status == "all" else status)
        return render_template("tasks.html", tasks=rows, status=status)

    @app.get("/tasks/<int:task_id>")
    def task_detail(task_id):
        task = store.get_task(get_db(), task_id)
        if task is None:
            abort(404)
        return render_template("task.html", task=task,
                               history=store.task_history(get_db(), task_id))

    @app.post("/tasks/<int:task_id>")
    def task_update(task_id):
        status = request.form.get("status")
        if status is not None and status not in store.STATUSES:
            abort(400, "Unknown status.")
        if not store.update_task(get_db(), task_id, status=status,
                                 owner=request.form.get("owner")):
            abort(404)
        if request.form.get("next") == "list":
            return redirect(url_for("tasks"))
        return redirect(url_for("task_detail", task_id=task_id))


def _check_batch(tasks) -> str | None:
    if not tasks:
        return "Paste at least one task (one per line) or upload a file."
    if len(tasks) > MAX_BATCH:
        return f"Too many tasks: {len(tasks)} (limit {MAX_BATCH})."
    for number, task in enumerate(tasks, 1):
        error = _check_task(task)
        if error:
            return f"Task {number}: {error}"
    return None


app = create_app()

if __name__ == "__main__":
    app.run(host="127.0.0.1", debug=False)
