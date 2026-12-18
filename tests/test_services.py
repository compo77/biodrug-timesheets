from datetime import date, time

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
