-- Absence requests and vacation balances.
.headers on
.mode column

-- Requests waiting for approval
SELECT r.id, u.full_name, r.leave_type, r.start_date, r.end_date,
       r.working_days, r.note, r.created_at
FROM leave_requests r
JOIN users u ON u.id = r.user_id
WHERE r.status = 'PENDING'
ORDER BY r.created_at;

-- Approved absences that overlap a given period
SELECT u.full_name, r.leave_type, r.start_date, r.end_date, r.working_days
FROM leave_requests r
JOIN users u ON u.id = r.user_id
WHERE r.status = 'APPROVED'
  AND r.start_date <= '2026-12-31'
  AND r.end_date   >= '2026-12-01'
ORDER BY r.start_date;

-- Vacation balance per active employee for 2026
SELECT u.full_name,
       u.vacation_days_per_year AS entitlement,
       COALESCE(SUM(CASE WHEN r.status = 'APPROVED' THEN r.working_days END), 0) AS approved,
       COALESCE(SUM(CASE WHEN r.status = 'PENDING'  THEN r.working_days END), 0) AS pending,
       u.vacation_days_per_year
         - COALESCE(SUM(CASE WHEN r.status IN ('APPROVED', 'PENDING') THEN r.working_days END), 0) AS remaining
FROM users u
LEFT JOIN leave_requests r
       ON r.user_id = u.id
      AND r.leave_type = 'VACATION'
      AND strftime('%Y', r.start_date) = '2026'
WHERE u.is_active = 1
GROUP BY u.id
ORDER BY u.full_name;

-- Who decided on which request, and the decision note
SELECT r.id, u.full_name AS employee, r.status, a.full_name AS decided_by,
       r.decided_at, r.decision_note
FROM leave_requests r
JOIN users u ON u.id = r.user_id
LEFT JOIN users a ON a.id = r.decided_by_id
WHERE r.decided_by_id IS NOT NULL
ORDER BY r.decided_at DESC;

-- Rejected or cancelled requests
SELECT u.full_name, r.leave_type, r.start_date, r.end_date, r.status, r.decision_note
FROM leave_requests r
JOIN users u ON u.id = r.user_id
WHERE r.status IN ('REJECTED', 'CANCELLED')
ORDER BY r.start_date DESC;
