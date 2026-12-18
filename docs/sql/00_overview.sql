-- Row counts per table + schema summary.
.headers on
.mode column
SELECT 'users' AS tbl, COUNT(*) AS rows FROM users
UNION ALL SELECT 'time_entries', COUNT(*) FROM time_entries
UNION ALL SELECT 'leave_requests', COUNT(*) FROM leave_requests
UNION ALL SELECT 'notifications', COUNT(*) FROM notifications;
