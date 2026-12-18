-- Users, roles and totals.
.headers on
.mode column

-- All users
SELECT id, full_name, email, role, is_active, vacation_days_per_year
FROM users
ORDER BY full_name;

-- Administrators only
SELECT full_name, email FROM users WHERE role = 'ADMIN' ORDER BY full_name;

-- Entries and hours per user (all time)
SELECT u.full_name,
       COUNT(t.id)                       AS entries,
       ROUND(COALESCE(SUM(t.hours), 0), 2) AS total_hours
FROM users u
LEFT JOIN time_entries t ON t.user_id = u.id
GROUP BY u.id
ORDER BY total_hours DESC;
