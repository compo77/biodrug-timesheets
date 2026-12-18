-- Management reports.
.headers on
.mode column

-- Monthly summary: hours, days worked, average per day, absence days
SELECT u.full_name,
       COUNT(DISTINCT t.work_date)                          AS days_worked,
       ROUND(COALESCE(SUM(t.hours), 0), 2)                  AS hours,
       ROUND(COALESCE(SUM(t.hours), 0) / NULLIF(COUNT(DISTINCT t.work_date), 0), 2) AS avg_per_day,
       (SELECT COALESCE(SUM(r.working_days), 0)
          FROM leave_requests r
         WHERE r.user_id = u.id
           AND r.status = 'APPROVED'
           AND strftime('%Y-%m', r.start_date) = '2026-11') AS absence_days
FROM users u
LEFT JOIN time_entries t
       ON t.user_id = u.id AND strftime('%Y-%m', t.work_date) = '2026-11'
WHERE u.is_active = 1
GROUP BY u.id
ORDER BY hours DESC;

-- Year overview per month (team totals)
SELECT strftime('%Y-%m', work_date) AS month,
       COUNT(DISTINCT user_id)       AS employees,
       ROUND(SUM(hours), 2)          AS total_hours
FROM time_entries
WHERE strftime('%Y', work_date) = '2026'
GROUP BY month
ORDER BY month;

-- Work-type mix per employee for the year
SELECT u.full_name,
       ROUND(SUM(CASE WHEN t.work_type = 'OFFICE'        THEN t.hours ELSE 0 END), 2) AS office,
       ROUND(SUM(CASE WHEN t.work_type = 'HOME_OFFICE'   THEN t.hours ELSE 0 END), 2) AS home_office,
       ROUND(SUM(CASE WHEN t.work_type = 'BUSINESS_TRIP' THEN t.hours ELSE 0 END), 2) AS business_trip,
       ROUND(SUM(CASE WHEN t.work_type = 'OTHER'         THEN t.hours ELSE 0 END), 2) AS other
FROM time_entries t
JOIN users u ON u.id = t.user_id
WHERE strftime('%Y', t.work_date) = '2026'
GROUP BY u.id
ORDER BY u.full_name;

-- Export-style flat list (paste into a CSV with: sqlite3 -csv ...)
SELECT u.full_name, t.work_date, t.start_time, t.end_time, t.break_minutes,
       t.work_type, t.hours, COALESCE(t.note, '') AS note
FROM time_entries t
JOIN users u ON u.id = t.user_id
WHERE strftime('%Y-%m', t.work_date) = '2026-11'
ORDER BY u.full_name, t.work_date;
