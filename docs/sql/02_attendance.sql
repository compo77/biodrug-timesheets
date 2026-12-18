-- Attendance queries. Change the month/date literals to suit.
.headers on
.mode column

-- All entries for November 2026
SELECT u.full_name, t.work_date, t.start_time, t.end_time,
       t.break_minutes, t.work_type, t.hours, t.note
FROM time_entries t
JOIN users u ON u.id = t.user_id
WHERE strftime('%Y-%m', t.work_date) = '2026-11'
ORDER BY t.work_date, u.full_name;

-- Hours per employee for one month
SELECT u.full_name,
       COUNT(DISTINCT t.work_date)          AS days_worked,
       ROUND(SUM(t.hours), 2)               AS hours
FROM time_entries t
JOIN users u ON u.id = t.user_id
WHERE strftime('%Y-%m', t.work_date) = '2026-11'
GROUP BY u.id
ORDER BY hours DESC;

-- Hours per work type for one month (team-wide)
SELECT t.work_type, COUNT(*) AS entries, ROUND(SUM(t.hours), 2) AS hours
FROM time_entries t
WHERE strftime('%Y-%m', t.work_date) = '2026-11'
GROUP BY t.work_type
ORDER BY hours DESC;

-- Who was in the office on a given day
SELECT u.full_name, t.start_time, t.end_time, t.work_type
FROM time_entries t
JOIN users u ON u.id = t.user_id
WHERE t.work_date = '2026-11-26'
ORDER BY t.start_time;

-- Last 7 days
SELECT u.full_name, t.work_date, t.hours
FROM time_entries t
JOIN users u ON u.id = t.user_id
WHERE t.work_date >= date('now', '-7 days')
ORDER BY t.work_date DESC, u.full_name;

-- Weekend entries (0 = Sunday, 6 = Saturday)
SELECT u.full_name, t.work_date, t.hours, t.note
FROM time_entries t
JOIN users u ON u.id = t.user_id
WHERE strftime('%w', t.work_date) IN ('0', '6')
ORDER BY t.work_date;

-- Entries an administrator changed
SELECT u.full_name AS employee, t.work_date, t.hours, a.full_name AS edited_by
FROM time_entries t
JOIN users u ON u.id = t.user_id
LEFT JOIN users a ON a.id = t.edited_by_admin_id
WHERE t.edited_by_admin_id IS NOT NULL
ORDER BY t.work_date DESC;

-- Data quality: entries whose stored hours don't match start/end/break
SELECT t.id, u.full_name, t.work_date, t.start_time, t.end_time, t.break_minutes, t.hours,
       ROUND((strftime('%s', '2000-01-01 ' || t.end_time)
            - strftime('%s', '2000-01-01 ' || t.start_time)) / 3600.0
            - t.break_minutes / 60.0, 2) AS expected_hours
FROM time_entries t
JOIN users u ON u.id = t.user_id
WHERE ABS(t.hours - ((strftime('%s', '2000-01-01 ' || t.end_time)
                    - strftime('%s', '2000-01-01 ' || t.start_time)) / 3600.0
                    - t.break_minutes / 60.0)) > 0.01;

-- Data quality: end time not after start time
SELECT t.id, u.full_name, t.work_date, t.start_time, t.end_time
FROM time_entries t
JOIN users u ON u.id = t.user_id
WHERE t.end_time <= t.start_time;
