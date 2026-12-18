# Timesheets (biodrug-timesheets)

A simple attendance system for a small company (about 10 people):

- **Employees** record hours worked (date, start, end, break, work type, note), including retroactively, e.g. at the end of the week, and view a monthly summary.
- **Employees** submit vacation and absence requests (vacation, doctor's appointment, sick leave, family member care, unpaid leave, etc.). The system counts working days (excluding weekends and public holidays) and checks the vacation balance.
- **Administrators** (one or more) approve or reject requests. Approval by any one administrator is enough. The employee is notified of the outcome, and the vacation balance is updated automatically.
- **Administrators** see everyone's attendance, can correct or delete incorrect entries, view monthly and yearly reports, and export everything to Excel.

## Tech stack

| Layer      | Technology                                                                 |
|------------|----------------------------------------------------------------------------|
| Backend    | Python 3.13, Flask 3, Flask-SQLAlchemy, Flask-Login, Flask-WTF (CSRF)      |
| Database   | SQLite by default (file in `instance/`); any SQLAlchemy database via `DATABASE_URL` |
| Frontend   | Jinja2 templates + Bootstrap 5 (server-side rendering)                     |
| Export     | openpyxl (`.xlsx` with summary, attendance and absence sheets)             |
| Holidays   | `holidays` library (default country: SK / Slovakia)                        |
| Server     | gunicorn (Docker)                                                          |
| Tests      | pytest (57 tests: calculations, vacation rules, approval workflow, change history, views, export) |
| Packaging  | [uv](https://docs.astral.sh/uv/) (`pyproject.toml` + `uv.lock`)            |

## Quick start (local)

Requirements: [uv](https://docs.astral.sh/uv/getting-started/installation/) and `make`. uv downloads the Python version pinned in `.python-version` by itself, so the system or conda Python does not matter.

```bash
make install            # creates .venv with the locked dependencies (uv sync)
cp .env.example .env    # optional: set SECRET_KEY, company name, SMTP, ...
make init-db            # creates the tables
make create-admin       # creates the first administrator (interactive)
make run                # http://127.0.0.1:8000
```

To try it with sample data (8 employees, 2 administrators, password `password1234`):

```bash
make seed-demo
# admin@example.com / admin2@example.com / employee1@example.com ...
```

> `seed-demo` only works on an empty database. To reset everything: `make clean`.

## Docker

```bash
cp .env.example .env            # set SECRET_KEY to a long random value (required)
make docker-up                  # docker compose up -d --build
docker compose exec app flask --app wsgi create-admin
```

The app runs at `http://localhost:8000` (change the port with `PORT`). The database lives in the named volume `data` (mounted at `/app/instance`), so data survives container restarts and rebuilds. Health check: `http://localhost:8000/healthz`.

## Configuration

Environment variables (or `.env`, see [.env.example](.env.example)):

| Variable | Meaning | Default |
|----------|---------|---------|
| `SECRET_KEY` | Signs sessions and CSRF tokens. Placeholders (`change-me`, …) and values shorter than 16 characters are refused at startup. | empty = a random key is generated once into `instance/secret_key` |
| `DATABASE_URL` | SQLAlchemy database URL | `sqlite:///instance/timesheets.db` |
| `COMPANY_NAME` | Name shown in the header | `My company` |
| `COUNTRY_HOLIDAYS` | Country code for public holidays | `SK` |
| `DEFAULT_VACATION_DAYS` | Default vacation entitlement (days/year) | `20` |
| `TIMESHEET_LOCK_DAY` | Day of the following month (1–28) after which employees can no longer add, change or delete entries of a month; administrators still can | `0` = never closed |
| `MAIL_SERVER`, `MAIL_PORT`, `MAIL_USERNAME`, `MAIL_PASSWORD`, `MAIL_USE_TLS`, `MAIL_FROM` | SMTP for e-mail notifications | empty = in-app notifications only |
| `SESSION_COOKIE_SECURE` | `1` when served over HTTPS | `0` |
| `GUNICORN_WORKERS`, `PORT` | Server settings in Docker | `2`, `8000` |

If `MAIL_SERVER` is not set, notifications are stored in the app (the 🔔 icon) and e-mails are only logged. An SMTP failure never blocks a business action such as approving a request.

## Rules and calculations

- **Hours worked** = (end − start − break), in hours, rounded to 2 decimals. Validation: end must be later than start, break cannot be negative or longer than the interval, and the date cannot be more than one day in the future or before 1.1.2000.
- **Working days of a request** = Monday–Friday, excluding public holidays in the selected period.
- **Vacation balance** (per calendar year) = entitlement − approved vacation − pending requests. A request over New Year is split: each year is charged only for the working days that fall into it. A request that exceeds the balance is rejected, and an administrator cannot approve it either if it would exceed the entitlement.
- A request can be at most one year long and end at most two years ahead.
- Requests may not overlap (pending or approved). An employee can cancel their own pending request, and an approved one until the day before it starts. An administrator can cancel any approved request (request detail → "Cancel approved absence"); the days return to the balance and the employee is notified.
- An administrator can change or delete **any** attendance entry; a corrected entry is marked "edited by admin" and the employee can no longer change or delete it. Employees can only edit or delete their own entries.
- Every created, changed and deleted attendance entry is recorded (who, when, before/after) and shown to administrators under Administration → Attendance change history.
- Reports and the export include deactivated employees for the periods in which they have data (marked "inactive").
- Work types: Office, Home office, Business trip, Blood donation, Funeral, Family member care (caregiver leave), Other. Leave types: Vacation, Doctor's appointment, Sick leave, Family member care (caregiver leave), Unpaid leave, Other.

## Project structure

```
app/
  __init__.py        # application factory, context processors, error pages
  config.py          # configuration from environment variables
  extensions.py      # db, login manager, CSRF
  models.py          # User, TimeEntry, TimeEntryAudit, LeaveRequest, Notification + enums
  forms.py           # WTForms forms
  services.py        # business logic: hours, working days, balance, approvals, notifications, reports
  exports.py         # Excel export (openpyxl)
  cli.py             # flask commands: init-db, create-admin, seed-demo
  blueprints/
    auth.py          # login / logout
    employee.py      # timesheet, requests, notifications, password change
    admin.py         # approvals, all attendance, reports, export, users
    helpers.py       # admin_required, month selection
  templates/         # Jinja2 + Bootstrap 5
  static/css/app.css
tests/               # pytest (services + HTTP views)
wsgi.py              # entry point for gunicorn / flask CLI
pyproject.toml       # dependencies (runtime + dev group)
uv.lock              # exact locked versions, used locally and in Docker
Dockerfile, docker-compose.yml, Makefile, pytest.ini
```

## Make targets

```
make help          list all targets
make install       .venv with runtime dependencies
make dev           .venv with runtime + development dependencies
make lock          update uv.lock after editing pyproject.toml
make test          run pytest
make lint          run ruff check
make fmt           run ruff check --fix
make run           development server (debug)
make docker-up     docker compose up -d --build
make docker-logs   container logs
make clean         remove caches and the local database
```

## How it works (for users)

1. **Hours:** Hours worked → "+ Add entry". Enter the date, start and end times, the break in minutes, and the work type. Hours are calculated automatically and appear in the monthly summary.
2. **Vacation:** Vacation & absence → "+ New request". Administrators are notified; you receive a notification when a decision is made.
3. **Administrator:** Administration → Pending requests → open a request → approve or reject (optionally with a note).

## Limitations and next steps

- **Migrations:** tables are created with `init-db` or on startup (`db.create_all`), which also adds new tables (such as `time_entry_audit`) to an existing database. Changing an existing table will require Flask-Migrate (Alembic).
- **Password reset:** not implemented. An administrator can change a user's password in user management; employees can change theirs under "Change password".
- **Overlapping hours:** the system does not check whether two entries on the same day overlap in time.
- **Half-day vacation** and carrying over balances between years are not supported.
- **Database:** SQLite is sufficient for about 10 users. For PostgreSQL, set `DATABASE_URL` and add `psycopg[binary]` (`uv add "psycopg[binary]"`). This option has not been tested.
- **Authentication:** e-mail and password only (no SSO or 2FA). Run it behind an HTTPS reverse proxy (nginx, Caddy, Traefik) and set `SESSION_COOKIE_SECURE=1`.
