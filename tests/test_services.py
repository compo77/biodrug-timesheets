from datetime import date, time, timedelta

import pytest

from app import services
from app.extensions import db
from app.models import (
    LeaveRequest,
    LeaveStatus,
    LeaveType,
    Notification,
    TimeEntry,
    WorkType,
    compute_hours,
)
from app.services import TimeEntryData, ValidationError
from tests.conftest import make_user


# --- hours ---------------------------------------------------------------- #
def test_compute_hours_subtracts_break():
    assert compute_hours(time(7, 30), time(16, 0), 30) == 8.0
    assert compute_hours(time(8, 0), time(8, 45), 0) == 0.75


def _data(start, end, brk=0, day=date(2026, 3, 2)):
    return TimeEntryData(day, start, end, brk, WorkType.OFFICE, None)


def test_validate_time_entry_rejects_bad_intervals():
    with pytest.raises(ValidationError):
        services.validate_time_entry(_data(time(9, 0), time(8, 0)))
    with pytest.raises(ValidationError):
        services.validate_time_entry(_data(time(9, 0), time(9, 30), brk=30))
    with pytest.raises(ValidationError):
        services.validate_time_entry(_data(time(9, 0), time(17, 0), brk=-5))


def test_validate_time_entry_rejects_far_future(app):
    from datetime import timedelta
    with app.app_context():
        future = date.today() + timedelta(days=10)
        with pytest.raises(ValidationError):
            services.validate_time_entry(_data(time(8, 0), time(16, 0), day=future))


# --- working days ----------------------------------------------------------- #
def test_working_days_skip_weekends(app):
    with app.app_context():
        # Mon 2 Mar – Sun 8 Mar 2026 -> 5 working days
        assert services.count_working_days(date(2026, 3, 2), date(2026, 3, 8)) == 5


def test_working_days_skip_public_holidays(app):
    with app.app_context():
        # Thu 24.12. – Mon 28.12.2026: 24., 25., 26. are holidays in SK -> only Mon 28.12.
        assert services.count_working_days(date(2026, 12, 24), date(2026, 12, 28)) == 1


# --- leave ------------------------------------------------------------------ #
def test_vacation_request_consumes_balance(app, employee):
    with app.app_context():
        emp = db.session.get(type(employee), employee.id)
        services.create_leave_request(emp, LeaveType.VACATION, date(2026, 3, 2), date(2026, 3, 6), None)
        balance = services.vacation_balance(emp, 2026)
        assert balance == {"total": 20, "approved": 0, "pending": 5, "remaining": 15}


def test_vacation_request_over_balance_is_rejected(app, employee):
    with app.app_context():
        emp = db.session.get(type(employee), employee.id)
        with pytest.raises(ValidationError, match="Not enough vacation"):
            services.create_leave_request(emp, LeaveType.VACATION, date(2026, 3, 2), date(2026, 4, 30), None)


def test_overlapping_leave_is_rejected(app, employee):
    with app.app_context():
        emp = db.session.get(type(employee), employee.id)
        services.create_leave_request(emp, LeaveType.DOCTOR, date(2026, 3, 3), date(2026, 3, 3), None)
        with pytest.raises(ValidationError, match="already another absence"):
            services.create_leave_request(emp, LeaveType.UNPAID, date(2026, 3, 2), date(2026, 3, 4), None)


def test_leave_without_working_days_is_rejected(app, employee):
    with app.app_context():
        emp = db.session.get(type(employee), employee.id)
        with pytest.raises(ValidationError, match="working days"):
            services.create_leave_request(emp, LeaveType.DOCTOR, date(2026, 3, 7), date(2026, 3, 8), None)


def test_approve_updates_balance_and_notifies_employee(app, employee, admin):
    with app.app_context():
        emp = db.session.get(type(employee), employee.id)
        adm = db.session.get(type(admin), admin.id)
        req = services.create_leave_request(emp, LeaveType.VACATION, date(2026, 3, 2), date(2026, 3, 6), None)
        services.decide_leave_request(req, adm, approve=True, decision_note="OK")
        req = db.session.get(LeaveRequest, req.id)
        assert req.status == LeaveStatus.APPROVED
        assert req.decided_by_id == adm.id
        assert services.vacation_balance(emp, 2026)["remaining"] == 15
        notes = Notification.query.filter_by(user_id=emp.id).all()
        assert any("approved" in n.message for n in notes)


def test_reject_releases_balance(app, employee, admin):
    with app.app_context():
        emp = db.session.get(type(employee), employee.id)
        adm = db.session.get(type(admin), admin.id)
        req = services.create_leave_request(emp, LeaveType.VACATION, date(2026, 3, 2), date(2026, 3, 6), None)
        services.decide_leave_request(req, adm, approve=False, decision_note=None)
        assert services.vacation_balance(emp, 2026)["remaining"] == 20


def test_cannot_decide_twice(app, employee, admin):
    with app.app_context():
        emp = db.session.get(type(employee), employee.id)
        adm = db.session.get(type(admin), admin.id)
        req = services.create_leave_request(emp, LeaveType.DOCTOR, date(2026, 3, 2), date(2026, 3, 2), None)
        services.decide_leave_request(req, adm, approve=True, decision_note=None)
        with pytest.raises(ValidationError, match="already been processed"):
            services.decide_leave_request(req, adm, approve=False, decision_note=None)


def test_employee_cannot_decide(app, employee):
    with app.app_context():
        emp = db.session.get(type(employee), employee.id)
        req = services.create_leave_request(emp, LeaveType.DOCTOR, date(2026, 3, 2), date(2026, 3, 2), None)
        with pytest.raises(ValidationError, match="Only an administrator"):
            services.decide_leave_request(req, emp, approve=True, decision_note=None)


def test_admins_are_notified_about_new_request(app, employee, admin, admin2):
    with app.app_context():
        emp = db.session.get(type(employee), employee.id)
        services.create_leave_request(emp, LeaveType.DOCTOR, date(2026, 3, 2), date(2026, 3, 2), None)
        for a in (admin, admin2):
            assert Notification.query.filter_by(user_id=a.id).count() == 1


def test_cancel_only_own_pending(app, employee, admin):
    with app.app_context():
        emp = db.session.get(type(employee), employee.id)
        req = services.create_leave_request(emp, LeaveType.DOCTOR, date(2026, 3, 2), date(2026, 3, 2), None)
        other = make_user("other@example.com")
        with pytest.raises(ValidationError):
            services.cancel_leave_request(req, other)
        services.cancel_leave_request(req, emp)
        assert db.session.get(LeaveRequest, req.id).status == LeaveStatus.CANCELLED


# --- reports ---------------------------------------------------------------- #
def test_monthly_report_totals(app, employee):
    with app.app_context():
        emp = db.session.get(type(employee), employee.id)
        for day, hours_end in [(2, time(16, 0)), (3, time(12, 0))]:
            e = TimeEntry(user=emp, work_date=date(2026, 3, day), start_time=time(8, 0),
                          end_time=hours_end, break_minutes=30, work_type=WorkType.OFFICE,
                          hours=compute_hours(time(8, 0), hours_end, 30))
            db.session.add(e)
        db.session.commit()
        rows = {r["user"].id: r for r in services.monthly_report(2026, 3)}
        assert float(rows[emp.id]["hours"]) == 11.0  # 7.5 h + 3.5 h
        assert rows[emp.id]["days_worked"] == 2


# --- attendance history and locks ------------------------------------------- #
def _saved_entry(emp, day=None):
    day = day or date.today() - timedelta(days=2)
    return services.save_time_entry(TimeEntry(user_id=emp.id), _data(time(8, 0), time(16, 0), 30, day), emp)


def test_entry_changes_are_recorded(app, employee, admin):
    entry = _saved_entry(employee)
    entry_id = entry.id
    day = entry.work_date
    services.save_time_entry(entry, _data(time(8, 0), time(12, 0), 0, day), admin, as_admin=True)
    services.delete_time_entry(entry, admin, as_admin=True)

    history = services.entry_history(entry_id)
    assert [h.action for h in history] == ["deleted", "updated", "created"]
    assert history[1].actor_id == admin.id
    assert "7.50 h" in history[1].before and "4.00 h" in history[1].after
    assert history[0].after is None  # still readable after the entry is gone


def test_employee_cannot_change_admin_corrected_entry(app, employee, admin):
    entry = _saved_entry(employee)
    day = entry.work_date
    services.save_time_entry(entry, _data(time(8, 0), time(12, 0), 0, day), admin, as_admin=True)

    with pytest.raises(ValidationError, match="corrected by an administrator"):
        services.save_time_entry(entry, _data(time(6, 0), time(22, 0), 0, day), employee)
    with pytest.raises(ValidationError, match="corrected by an administrator"):
        services.delete_time_entry(entry, employee)
    assert float(db.session.get(TimeEntry, entry.id).hours) == 4.0


def test_invalid_data_leaves_entry_untouched(app, employee):
    entry = _saved_entry(employee)
    with pytest.raises(ValidationError):
        services.save_time_entry(entry, _data(time(17, 0), time(9, 0), 0, entry.work_date), employee)
    assert entry.start_time == time(8, 0)


def test_closed_month_blocks_employee_but_not_admin(app, employee, admin):
    app.config["TIMESHEET_LOCK_DAY"] = 5
    assert services.is_month_closed(date(2026, 3, 31), today=date(2026, 4, 5)) is False
    assert services.is_month_closed(date(2026, 3, 31), today=date(2026, 4, 6)) is True
    assert services.is_month_closed(date(2026, 12, 1), today=date(2027, 1, 6)) is True

    old_day = date(2025, 3, 3)
    with pytest.raises(ValidationError, match="already closed"):
        services.save_time_entry(TimeEntry(user_id=employee.id), _data(time(8, 0), time(16, 0), 0, old_day), employee)
    entry = services.save_time_entry(
        TimeEntry(user_id=employee.id), _data(time(8, 0), time(16, 0), 0, old_day), admin, as_admin=True
    )
    with pytest.raises(ValidationError, match="already closed"):
        services.delete_time_entry(entry, employee)


def test_months_are_open_by_default(app):
    assert services.is_month_closed(date(2020, 1, 1)) is False


# --- date limits ------------------------------------------------------------ #
def test_entry_before_min_date_is_rejected(app):
    with pytest.raises(ValidationError, match="cannot be earlier"):
        services.validate_time_entry(_data(time(8, 0), time(16, 0), 0, date(1900, 1, 1)))


def test_leave_date_limits(app, employee):
    with pytest.raises(ValidationError, match="too far in the future"):
        services.create_leave_request(employee, LeaveType.OTHER, date(9999, 12, 30), date(9999, 12, 31), None)
    with pytest.raises(ValidationError, match="cannot be earlier"):
        services.create_leave_request(employee, LeaveType.OTHER, date(1900, 1, 1), date(1900, 1, 5), None)
    start = date.today() + timedelta(days=10)
    with pytest.raises(ValidationError, match="longer than one year"):
        services.create_leave_request(employee, LeaveType.SICK_LEAVE, start, start + timedelta(days=400), None)


def test_holiday_calendar_is_built_once_per_year(app, monkeypatch):
    calls = []
    original = services.holiday_calendar
    monkeypatch.setattr(services, "holiday_calendar", lambda year: calls.append(year) or original(year))
    services.count_working_days(date(2026, 12, 1), date(2027, 1, 31))
    assert calls == [2026, 2027]


# --- vacation across New Year ----------------------------------------------- #
def test_vacation_over_new_year_is_split_between_years(app, employee):
    # 21.12.2026–15.1.2027: 7 working days in 2026, 9 in 2027 (SK public holidays).
    req = services.create_leave_request(employee, LeaveType.VACATION, date(2026, 12, 21), date(2027, 1, 15), None)
    in_2026 = services.working_days_in_year(req.start_date, req.end_date, 2026)
    in_2027 = services.working_days_in_year(req.start_date, req.end_date, 2027)
    assert in_2026 > 0 and in_2027 > 0
    assert in_2026 + in_2027 == req.working_days
    assert services.vacation_balance(employee, 2026)["remaining"] == 20 - in_2026
    assert services.vacation_balance(employee, 2027)["remaining"] == 20 - in_2027


def test_vacation_over_new_year_checks_each_year(app, admin):
    emp = make_user("few@example.com", vacation=3)
    with pytest.raises(ValidationError, match="Not enough vacation days in 2026"):
        services.create_leave_request(emp, LeaveType.VACATION, date(2026, 12, 21), date(2027, 1, 5), None)
    # Two days at the end of December and one in January fit into 3 + 3.
    req = services.create_leave_request(emp, LeaveType.VACATION, date(2026, 12, 30), date(2027, 1, 4), None)
    services.decide_leave_request(req, admin, True, None)
    assert services.vacation_balance(emp, 2026)["approved"] == 2
    assert services.vacation_balance(emp, 2027)["approved"] == 1
    rows = {r["user"].id: r for r in services.yearly_report(2027)}
    assert rows[emp.id]["leave_days"] == 1


# --- cancelling approved leave ---------------------------------------------- #
def test_admin_can_cancel_approved_leave(app, employee, admin):
    req = services.create_leave_request(employee, LeaveType.VACATION, date(2026, 3, 2), date(2026, 3, 6), None)
    with pytest.raises(ValidationError, match="Only approved"):
        services.revoke_leave_request(req, admin, None)
    services.decide_leave_request(req, admin, True, None)
    with pytest.raises(ValidationError, match="Only an administrator"):
        services.revoke_leave_request(req, employee, None)

    services.revoke_leave_request(req, admin, "Plans changed")
    assert req.status == LeaveStatus.CANCELLED
    assert req.decision_note == "Plans changed"
    assert services.vacation_balance(employee, 2026)["remaining"] == 20
    assert any("cancelled by an administrator" in n.message
               for n in Notification.query.filter_by(user_id=employee.id))


def test_employee_can_cancel_approved_leave_only_before_it_starts(app, employee, admin):
    future = date.today() + timedelta(days=30)
    upcoming = services.create_leave_request(employee, LeaveType.OTHER, future, future + timedelta(days=6), None)
    started = services.create_leave_request(employee, LeaveType.OTHER, date(2026, 3, 2), date(2026, 3, 6), None)
    services.decide_leave_request(upcoming, admin, True, None)
    services.decide_leave_request(started, admin, True, None)

    with pytest.raises(ValidationError, match="not started yet"):
        services.cancel_leave_request(started, employee)
    services.cancel_leave_request(upcoming, employee)
    assert upcoming.status == LeaveStatus.CANCELLED
    assert any("cancelled an approved absence" in n.message
               for n in Notification.query.filter_by(user_id=admin.id))


# --- reports keep deactivated users ----------------------------------------- #
def test_reports_keep_deactivated_user_with_data(app, employee):
    _saved_entry(employee, date(2026, 3, 2))
    idle = make_user("idle@example.com")
    employee.is_active_employee = False
    idle.is_active_employee = False
    db.session.commit()

    monthly = {r["user"].id: r for r in services.monthly_report(2026, 3)}
    assert float(monthly[employee.id]["hours"]) == 7.5
    assert idle.id not in monthly
    assert employee.id not in {r["user"].id for r in services.monthly_report(2026, 4)}
    yearly = {r["user"].id for r in services.yearly_report(2026)}
    assert employee.id in yearly and idle.id not in yearly
    assert employee.id not in {r["user"].id for r in services.yearly_report(2025)}
