# Ops Task Triage

A small, practical automation for operations teams: paste in incoming requests
(client messages, vendor updates, internal tasks) and get them triaged —
category, priority, suggested owner action, and a draft follow-up.

Built to match real operations work: 30+ open tasks a week, multiple accounts,
and follow-ups that must not fall through the cracks.

## What it does

- Classifies a task into Client, Vendor, Delivery, Billing or Internal. The
  category with the most keyword matches wins, and the order in `rules.json`
  breaks ties.
- Scores priority (Urgent, High, Normal or Low) from urgency words. Matching
  is whole-word with plurals included ("deliveries"), and negation is handled
  ("not urgent", "won't be late", "non-urgent"). Clauses end at punctuation,
  spaced dashes and "but", so "Payment not received - urgent" is still Urgent.
- Pulls out a **due date/time** ("tomorrow", "by Friday", "Dec 20",
  "in 3 days", "by 5pm") and an **account** name ("account Acme").
- Suggests the next action and a **draft follow-up** written for the category
  and priority.
- Explains **why**: every result lists the words that decided it.
- **Batch mode**: paste many tasks or upload a CSV, get them sorted most urgent
  first, and export them as CSV.
- **Task list** (SQLite): save tasks, set status/owner, see the change history,
  and spot overdue items.
- **JSON API** and a **CLI** with `--json`.

## Run it

```bash
pip install -r requirements.txt
python app.py
```

Then open http://127.0.0.1:5000. Pages: **Triage** (`/`), **Batch**
(`/batch`), **Tasks** (`/tasks`).

### With Docker

```bash
docker build -t ops-task-triage .
docker run -p 8000:8000 -v triage-data:/data -e OPS_TRIAGE_SECRET_KEY=change-me ops-task-triage
```

Then open http://127.0.0.1:8000.

## Command line

```bash
python triage.py "Client asking for urgent delivery update for account A, due today"
python triage.py --json "Vendor invoice is overdue"
python triage.py --batch tasks.csv            # or a .txt file, one task per line
python triage.py --batch tasks.csv --csv > triaged.csv
cat tasks.txt | python triage.py --batch -
```

## JSON API

```bash
curl -X POST http://127.0.0.1:5000/api/triage      -H "Content-Type: application/json"      -d '{"task": "Vendor invoice is overdue", "save": true}'
```

Send `{"tasks": ["...", "..."]}` to triage up to 500 tasks at once. The
response has `category`, `priority`, `next_action`, `draft_follow_up`,
`due_date`, `due_time`, `account` and `reasons` (plus `id` when saved).

## Example

Input: "Vendor invoice is overdue and the client is chasing delivery"

```
category: Billing
priority: Urgent
next_action: Check the invoice/payment status, then update the requester.
why: Category Billing: matched "invoice"
why: Priority Urgent: matched "overdue", "chasing"
```

## Configuration

| Setting | What it does |
|---|---|
| `rules.json` | Keywords, negators, next actions and follow-up templates. Copy it and edit your copy. |
| `OPS_TRIAGE_RULES` | Path to your own rules file. |
| `OPS_TRIAGE_DB` | SQLite database path (default `instance/tasks.db`). |
| `OPS_TRIAGE_SECRET_KEY` | Session key for the forms' CSRF protection. If unset, a random key is created and kept beside the database. |

Limits: 5,000 characters per task, 500 tasks per batch, 1 MB per request.

## Tech

Python, Flask, SQLite, plain HTML/CSS. No API key required — triage is
rule-based, so it runs offline and is easy to extend with an LLM classifier
later.

## Roadmap

- [ ] LLM-based classification option
- [ ] Trello / Google Sheets sync
- [ ] Email ingestion (Gmail)
- [ ] SLA timers and overdue alerts (due dates, status history and
      overdue flags are in place)

## Status

Portfolio project by Bassam Zafar (Operations Executive, BS AI — COMSATS
University Islamabad). This README was verified against the local project
files (`triage.py`, `app.py`, `requirements.txt`) in December 2026.
Contributions welcome — please open an issue for bugs or feature ideas.

## Development

```bash
pip install -r requirements-dev.txt
pytest -q
ruff check .
```

CI (GitHub Actions) runs the linter and tests on Python 3.10–3.13 and builds
the Docker image.

## License

MIT — see [LICENSE](LICENSE).
