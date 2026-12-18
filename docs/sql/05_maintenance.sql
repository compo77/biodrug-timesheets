-- Maintenance and integrity checks. Safe to run.
.headers on
.mode column

-- Database integrity and foreign keys
PRAGMA integrity_check;
PRAGMA foreign_key_check;

-- Orphaned rows (should return nothing)
SELECT 'time_entries without user' AS problem, COUNT(*) AS n
FROM time_entries WHERE user_id NOT IN (SELECT id FROM users)
UNION ALL
SELECT 'leave_requests without user', COUNT(*)
FROM leave_requests WHERE user_id NOT IN (SELECT id FROM users)
UNION ALL
SELECT 'notifications without user', COUNT(*)
FROM notifications WHERE user_id NOT IN (SELECT id FROM users);

-- Notifications still unread, per user
SELECT u.full_name, COUNT(*) AS unread
FROM notifications n
JOIN users u ON u.id = n.user_id
WHERE n.is_read = 0
GROUP BY u.id
ORDER BY unread DESC;

-- Database size and page info
PRAGMA page_count;
PRAGMA page_size;

-- DESTRUCTIVE examples below are commented out on purpose.
-- Run them only inside a transaction you can roll back, or after a backup.
-- BEGIN;
-- DELETE FROM notifications WHERE is_read = 1 AND created_at < date('now', '-180 days');
-- ROLLBACK;   -- or COMMIT;
