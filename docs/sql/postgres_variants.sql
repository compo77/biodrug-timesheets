-- PostgreSQL equivalents for the date-dependent queries in this folder.
-- Not used by the app today (it runs on SQLite). Untested here: no psql in this environment.
-- Booleans are true/false in PostgreSQL (SQLite stores 1/0).

-- Hours per employee for one month
SELECT u.full_name,
       COUNT(DISTINCT t.work_date)  AS days_worked,
       ROUND(SUM(t.hours), 2)       AS hours
FROM time_entries t
JOIN users u ON u.id = t.user_id
WHERE to_char(t.work_date, 'YYYY-MM') = '2026-11'
GROUP BY u.id, u.full_name
ORDER BY hours DESC;

-- Last 7 days
SELECT u.full_name, t.work_date, t.hours
FROM time_entries t
JOIN users u ON u.id = t.user_id
WHERE t.work_date >= CURRENT_DATE - INTERVAL '7 days'
ORDER BY t.work_date DESC;

-- Weekend entries (0 = Sunday, 6 = Saturday)
SELECT u.full_name, t.work_date, t.hours
FROM time_entries t
JOIN users u ON u.id = t.user_id
WHERE EXTRACT(DOW FROM t.work_date) IN (0, 6);

-- Active employees (boolean column)
SELECT full_name FROM users WHERE is_active = true ORDER BY full_name;

-- Year overview per month
SELECT to_char(work_date, 'YYYY-MM') AS month,
       COUNT(DISTINCT user_id)        AS employees,
       ROUND(SUM(hours), 2)           AS total_hours
FROM time_entries
WHERE EXTRACT(YEAR FROM work_date) = 2026
GROUP BY month
ORDER BY month;
