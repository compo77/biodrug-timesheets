import io
import re
import zipfile
from datetime import date, timedelta

from app.extensions import db
from app.models import LeaveRequest, LeaveStatus, LeaveType, TimeEntry, WorkType
from tests.conftest import login


def _entry_form(day, start="08:00", end="16:30", brk="30", work_type="office", note=""):
    return {
        "work_date": day.isoformat(),
        "start_time": start,
        "end_time": end,
        "break_minutes": brk,
        "work_type": work_type,
        "note": note,
    }


def test_anonymous_is_redirected_to_login(client):
    r = client.get("/timesheet/")
    assert r.status_code == 302
    assert "/auth/login" in r.location


def test_login_rejects_bad_password(client, employee):
    r = login(client, "emp@example.com", "wrong-password")
    assert r.status_code == 200
    assert "Wrong e-mail" in r.get_data(as_text=True)


def test_login_and_logout(client, employee):
    r = login(client, "emp@example.com")
    assert r.status_code == 302
    assert client.get("/timesheet/").status_code == 200
    client.post("/auth/logout")
    assert client.get("/timesheet/").status_code == 302


def test_inactive_user_cannot_login(client, employee, app):
    employee.is_active_employee = False
    db.session.commit()
    r = login(client, "emp@example.com")
    assert "Wrong e-mail" in r.get_data(as_text=True)


def _input_value(html, name):
    tag = re.search(rf'<input[^>]*name="{name}"[^>]*>', html).group()
    return re.search(r'value="([^"]*)"', tag).group(1)


def test_new_entry_form_prefills_usual_working_day(client, employee):
    login(client, "emp@example.com")
    html = client.get("/timesheet/new").get_data(as_text=True)
    assert _input_value(html, "start_time") == "08:30"
    assert _input_value(html, "end_time") == "17:00"
    assert _input_value(html, "break_minutes") == "30"


def test_saving_the_prefilled_entry_records_eight_hours(client, employee):
    login(client, "emp@example.com")
    day = date.today() - timedelta(days=1)
    html = client.get(f"/timesheet/new?date={day.isoformat()}").get_data(as_text=True)
    data = _entry_form(
        day,
        start=_input_value(html, "start_time"),
        end=_input_value(html, "end_time"),
        brk=_input_value(html, "break_minutes"),
    )
    client.post("/timesheet/new", data=data, follow_redirects=True)
    entry = TimeEntry.query.filter_by(work_date=day).one()
    assert entry.hours == 8


def test_admin_edit_form_keeps_saved_break(client, employee, admin):
    login(client, "emp@example.com")
    day = date.today() - timedelta(days=1)
    client.post("/timesheet/new", data=_entry_form(day, start="09:00", end="15:00", brk="0"))
    client.post("/auth/logout")
    login(client, "admin@example.com")
    entry = TimeEntry.query.filter_by(work_date=day).one()
    html = client.get(f"/admin/entries/{entry.id}/edit").get_data(as_text=True)
    assert _input_value(html, "break_minutes") == "0"
    assert _input_value(html, "end_time") == "15:00"


def test_employee_creates_retroactive_entry_and_sees_total(client, employee):
    login(client, "emp@example.com")
    day = date.today() - timedelta(days=4)
    r = client.post("/timesheet/new", data=_entry_form(day), follow_redirects=True)
    assert r.status_code == 200
    body = r.get_data(as_text=True)
    assert "Entry saved" in body
    assert "8.00 h" in body  # 08:00–16:30 minus 30 min


def test_invalid_entry_shows_error(client, employee):
    login(client, "emp@example.com")
    day = date.today() - timedelta(days=1)
    r = client.post("/timesheet/new", data=_entry_form(day, start="17:00", end="09:00"), follow_redirects=True)
    assert "End time must be later" in r.get_data(as_text=True)


def test_employee_cannot_edit_other_employees_entry(client, employee, admin, app):
    with app.app_context():
        e = TimeEntry(user_id=admin.id, work_date=date(2026, 3, 2), start_time=__import__("datetime").time(8),
                      end_time=__import__("datetime").time(16), break_minutes=0,
                      work_type=WorkType.OFFICE, hours=8)
        db.session.add(e)
        db.session.commit()
        entry_id = e.id
    login(client, "emp@example.com")
    assert client.get(f"/timesheet/{entry_id}/edit").status_code == 403
    assert client.post(f"/timesheet/{entry_id}/delete").status_code == 403


def test_leave_request_flow_end_to_end(client, employee, admin, app):
    login(client, "emp@example.com")
    start = date(2026, 3, 2)
    r = client.post("/leave/new", data={
        "leave_type": LeaveType.VACATION.value,
        "start_date": start.isoformat(),
        "end_date": (start + timedelta(days=4)).isoformat(),
        "note": "Chata",
    }, follow_redirects=True)
    assert "Request submitted" in r.get_data(as_text=True)

    with app.app_context():
        req = LeaveRequest.query.one()
        req_id = req.id
        assert req.status == LeaveStatus.PENDING
        assert req.working_days == 5

    # Admin sees it, the employee's balance shows it as pending.
    client.post("/auth/logout")
    login(client, "admin@example.com")
    assert "Pending requests" in client.get("/admin/").get_data(as_text=True)
    r = client.post(f"/admin/leave/{req_id}/decide", data={"action": "approve", "decision_note": "Ok"},
                    follow_redirects=True)
    assert "approved" in r.get_data(as_text=True)

    with app.app_context():
        assert db.session.get(LeaveRequest, req_id).status == LeaveStatus.APPROVED

    client.post("/auth/logout")
    login(client, "emp@example.com")
    body = client.get("/leave/").get_data(as_text=True)
    assert "Approved" in body
    assert "Remaining" in body
    notes = client.get("/notifications/").get_data(as_text=True)
    assert "was approved" in notes


def test_admin_pages_forbidden_for_employee(client, employee):
    login(client, "emp@example.com")
    for url in ["/admin/", "/admin/leave/", "/admin/attendance/", "/admin/reports/", "/admin/users/",
                "/admin/export"]:
        assert client.get(url).status_code == 403, url


def test_admin_can_correct_entry(client, employee, admin, app):
    import datetime as dt
    with app.app_context():
        e = TimeEntry(user_id=employee.id, work_date=date.today() - timedelta(days=2),
                      start_time=dt.time(8), end_time=dt.time(12), break_minutes=0,
                      work_type=WorkType.OFFICE, hours=4)
        db.session.add(e)
        db.session.commit()
        entry_id = e.id
    login(client, "admin@example.com")
    day = date.today() - timedelta(days=2)
    r = client.post(f"/admin/entries/{entry_id}/edit",
                    data=_entry_form(day, start="08:00", end="17:00", brk="60", work_type="home_office"),
                    follow_redirects=True)
    assert "Entry corrected" in r.get_data(as_text=True)
    with app.app_context():
        e = db.session.get(TimeEntry, entry_id)
        assert float(e.hours) == 8.0
        assert e.work_type == WorkType.HOME_OFFICE
        assert e.edited_by_admin_id is not None


def test_admin_export_is_valid_xlsx(client, admin, employee, app):
    login(client, "admin@example.com")
    r = client.get("/admin/export?year=2026&month=3")
    assert r.status_code == 200
    assert r.mimetype == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    with zipfile.ZipFile(io.BytesIO(r.data)) as z:
        assert "xl/workbook.xml" in z.namelist()


def test_reports_pages_render(client, admin, employee):
    login(client, "admin@example.com")
    assert client.get("/admin/reports/?year=2026&month=3").status_code == 200
    assert client.get("/admin/reports/?kind=yearly&year=2026").status_code == 200
    assert client.get("/admin/attendance/?year=2026&month=3").status_code == 200


def test_bad_month_returns_400(client, employee):
    login(client, "emp@example.com")
    assert client.get("/timesheet/?year=2026&month=13").status_code == 400


def test_admin_cannot_demote_self(client, admin):
    login(client, "admin@example.com")
    r = client.post(f"/admin/users/{admin.id}/edit", data={
        "email": "admin@example.com", "full_name": "Admin", "password": "",
        "role": "employee", "vacation_days_per_year": "20", "is_active_employee": "y",
    }, follow_redirects=True)
    assert "You cannot remove" in r.get_data(as_text=True)


def test_admin_creates_user_and_user_can_login(client, admin, app):
    login(client, "admin@example.com")
    r = client.post("/admin/users/new", data={
        "email": "new@example.com", "full_name": "New User", "password": "password12345",
        "role": "employee", "vacation_days_per_year": "25", "is_active_employee": "y",
    }, follow_redirects=True)
    assert "User created" in r.get_data(as_text=True)
    client.post("/auth/logout")
    r = login(client, "new@example.com", "password12345")
    assert r.status_code == 302


def test_employee_cannot_overwrite_admin_correction(client, employee, admin, app):
    day = date.today() - timedelta(days=2)
    login(client, "emp@example.com")
    client.post("/timesheet/new", data=_entry_form(day))
    entry_id = TimeEntry.query.one().id
    client.post("/auth/logout")

    login(client, "admin@example.com")
    client.post(f"/admin/entries/{entry_id}/edit", data=_entry_form(day, start="08:00", end="12:00", brk="0"))
    assert "Before:" in client.get(f"/admin/entries/{entry_id}/edit").get_data(as_text=True)
    client.post("/auth/logout")

    login(client, "emp@example.com")
    r = client.get(f"/timesheet/{entry_id}/edit", follow_redirects=True)
    assert "corrected by an administrator" in r.get_data(as_text=True)
    client.post(f"/timesheet/{entry_id}/edit", data=_entry_form(day, start="06:00", end="22:00", brk="0"))
    r = client.post(f"/timesheet/{entry_id}/delete", follow_redirects=True)
    assert "corrected by an administrator" in r.get_data(as_text=True)
    entry = db.session.get(TimeEntry, entry_id)
    assert entry is not None and float(entry.hours) == 4.0


def test_admin_sees_change_history_of_deleted_entry(client, employee, admin):
    day = date.today() - timedelta(days=2)
    login(client, "emp@example.com")
    client.post("/timesheet/new", data=_entry_form(day))
    entry_id = TimeEntry.query.one().id
    client.post(f"/timesheet/{entry_id}/delete")
    assert client.get("/admin/changes/").status_code == 403
    client.post("/auth/logout")

    login(client, "admin@example.com")
    body = client.get("/admin/changes/").get_data(as_text=True)
    assert "deleted" in body and "created" in body and "8.00 h" in body


def test_admin_revokes_approved_leave(client, employee, admin):
    login(client, "emp@example.com")
    client.post("/leave/new", data={"leave_type": "vacation", "start_date": "2026-03-02",
                                    "end_date": "2026-03-06", "note": ""})
    req_id = LeaveRequest.query.one().id
    assert client.post(f"/admin/leave/{req_id}/revoke").status_code == 403
    client.post("/auth/logout")

    login(client, "admin@example.com")
    client.post(f"/admin/leave/{req_id}/decide", data={"action": "approve", "decision_note": ""})
    assert "Cancel approved absence" in client.get(f"/admin/leave/{req_id}").get_data(as_text=True)
    r = client.post(f"/admin/leave/{req_id}/revoke", data={"decision_note": "Mistake"}, follow_redirects=True)
    assert "was cancelled" in r.get_data(as_text=True)
    assert db.session.get(LeaveRequest, req_id).status == LeaveStatus.CANCELLED
    assert client.get("/admin/leave/?status=cancelled").status_code == 200


def test_employee_cancels_upcoming_approved_leave(client, employee, admin):
    start = date.today() + timedelta(days=30)
    login(client, "emp@example.com")
    client.post("/leave/new", data={"leave_type": "other", "start_date": start.isoformat(),
                                    "end_date": (start + timedelta(days=6)).isoformat(), "note": ""})
    req_id = LeaveRequest.query.one().id
    client.post("/auth/logout")
    login(client, "admin@example.com")
    client.post(f"/admin/leave/{req_id}/decide", data={"action": "approve", "decision_note": ""})
    client.post("/auth/logout")

    login(client, "emp@example.com")
    assert "Cancel request" in client.get("/leave/").get_data(as_text=True)
    client.post(f"/leave/{req_id}/cancel")
    assert db.session.get(LeaveRequest, req_id).status == LeaveStatus.CANCELLED


def test_out_of_range_dates_do_not_crash(client, employee):
    login(client, "emp@example.com")
    r = client.post("/leave/new", data={"leave_type": "other", "start_date": "9999-12-30",
                                        "end_date": "9999-12-31", "note": ""})
    assert r.status_code == 200 and "too far in the future" in r.get_data(as_text=True)
    r = client.post("/timesheet/new", data=_entry_form(date(1900, 1, 1)))
    assert "cannot be earlier" in r.get_data(as_text=True)
    assert LeaveRequest.query.count() == 0 and TimeEntry.query.count() == 0


def test_export_keeps_user_text_as_text_and_inactive_users(client, admin, employee, app):
    import openpyxl

    day = date.today() - timedelta(days=2)
    formula = '=HYPERLINK("http://example.com","click")'
    login(client, "emp@example.com")
    client.post("/timesheet/new", data=_entry_form(day, note=formula))
    client.post("/auth/logout")
    employee.full_name = "=1+1"
    employee.is_active_employee = False
    db.session.commit()

    login(client, "admin@example.com")
    r = client.get(f"/admin/export?year={day.year}&month={day.month}")
    wb = openpyxl.load_workbook(io.BytesIO(r.data))
    cells = [c for ws in wb for row in ws.iter_rows(min_row=2) for c in row]
    assert not [c.value for c in cells if c.data_type == "f"]
    assert formula in [c.value for c in cells]
    assert "=1+1 (inactive)" in [row[0].value for row in wb["Summary"].iter_rows(min_row=2)]
    assert "inactive" in client.get(f"/admin/reports/?year={day.year}&month={day.month}").get_data(as_text=True)


def test_export_shows_days_within_month_for_leave_over_new_year(client, admin, employee, app):
    import openpyxl

    from app import services

    req = services.create_leave_request(employee, LeaveType.VACATION, date(2026, 12, 21), date(2027, 1, 15), None)
    services.decide_leave_request(req, admin, True, None)
    login(client, "admin@example.com")
    wb = openpyxl.load_workbook(io.BytesIO(client.get("/admin/export?year=2027&month=1").data))
    row = [c.value for c in next(wb["Absences"].iter_rows(min_row=2))]
    assert row[4] == req.working_days
    assert row[5] == services.working_days_in_year(date(2026, 12, 21), date(2027, 1, 15), 2027)
    assert row[5] < row[4]
    assert "Vacation 2027" in client.get(f"/admin/leave/{req.id}").get_data(as_text=True)
