# SQL query examples

The app stores its data in SQLite (`instance/timesheets.db` locally, `data/timesheets.db` on the Raspberry Pi). Enum values are stored in uppercase (`ADMIN`, `PENDING`, `OFFICE`), and dates are ISO text (`YYYY-MM-DD`).

## Run a script

The `sqlite3` command-line tool reads these files directly, including the `.headers` and `.mode` lines:

```bash
# Local database
sqlite3 instance/timesheets.db < docs/sql/02_attendance.sql

# Interactive session
sqlite3 -header -column instance/timesheets.db
sqlite> .read docs/sql/03_leave.sql
```

Export a query to CSV:

```bash
sqlite3 -header -csv instance/timesheets.db < docs/sql/04_reports.sql > report.csv
```

Run it against the Pi's database (copy the file first, so the live database isn't touched):

```bash
scp user@raspberrypi.local:/home/compo/biodrug-timesheets/data/timesheets.db /tmp/pi-copy.db
sqlite3 -header -column /tmp/pi-copy.db < docs/sql/00_overview.sql
```

## Files

| File | Contents |
|------|----------|
| `00_overview.sql` | Row counts per table |
| `01_users.sql` | Users, admins, hours per user |
| `02_attendance.sql` | Monthly entries, hours by person and work type, data-quality checks |
| `03_leave.sql` | Pending requests, vacation balances, decisions |
| `04_reports.sql` | Monthly and yearly reports, CSV export |
| `05_maintenance.sql` | Integrity checks, orphans, commented-out cleanup |
| `postgres_variants.sql` | PostgreSQL versions of the date queries (untested) |

Most queries use one month or year as a literal (for example `'2026-11'`). Change it before running.

## PostgreSQL

The project isn't set up for PostgreSQL yet. If you move to it, run `postgres_variants.sql` with `psql "postgresql://user:password@host:5432/timesheets" -f docs/sql/postgres_variants.sql`. Before that, the app needs `psycopg` installed and a `DATABASE_URL` set.
