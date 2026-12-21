"""Employee-facing pages: timesheet, leave requests, notifications, profile."""
from __future__ import annotations

import calendar
from datetime import date, time
from decimal import Decimal

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy import extract

from .. import services
from ..extensions import db
from ..forms import CancelForm, ChangePasswordForm, LeaveRequestForm, TimeEntryForm
from ..models import (
    LeaveRequest,
    LeaveStatus,
    LeaveType,
    Notification,
    TimeEntry,
    User,
    WorkType,
)
from ..services import TimeEntryData, ValidationError
from .helpers import period_from_args, shift_month

bp = Blueprint("timesheet", __name__)


@bp.route("/")
@login_required
def index():
    today = date.today()
    entries = services.month_entries(current_user, today.year, today.month)
    balance = services.vacation_balance(current_user, today.year)
    pending = LeaveRequest.query.filter_by(user_id=current_user.id, status=LeaveStatus.PENDING).count()
    recent = (
        TimeEntry.query.filter_by(user_id=current_user.id)
        .order_by(TimeEntry.work_date.desc(), TimeEntry.start_time.desc())
        .limit(6)
        .all()
    )
    extra = {}
    if current_user.is_admin:
        extra = {
            "requests_to_approve": LeaveRequest.query.filter_by(status=LeaveStatus.PENDING).count(),
            "team_hours": sum(
                (e.hours for e in TimeEntry.query.filter(
                    extract("year", TimeEntry.work_date) == today.year,
                    extract("month", TimeEntry.work_date) == today.month,
                ).all()),
                Decimal(0),
            ),
            "active_employees": User.query.filter_by(is_active_employee=True).count(),
        }
    return render_template(
        "employee/dashboard.html",
        today=today,
        month_hours=services.total_hours(entries),
        month_days=len({e.work_date for e in entries}),
        balance=balance,
        pending=pending,
        recent=recent,
        extra=extra,
    )


# --------------------------------------------------------------------------- #
# Timesheet
# --------------------------------------------------------------------------- #
@bp.route("/timesheet/")
@login_required
def month_view():
    year, month = period_from_args()
    entries = services.month_entries(current_user, year, month)
    prev_y, prev_m = shift_month(year, month, -1)
    next_y, next_m = shift_month(year, month, 1)

    # Calendar: Monday-first weeks, entries grouped per day.
    by_day: dict[date, list] = {}
    for e in entries:
        by_day.setdefault(e.work_date, []).append(e)
    holiday_names = services.holiday_calendar(year)
    weeks = []
    for week in calendar.Calendar(firstweekday=0).monthdatescalendar(year, month):
        row = []
        for d in week:
            day_entries = by_day.get(d, [])
            row.append({
                "date": d,
                "in_month": d.month == month,
                "is_today": d == date.today(),
                "is_weekend": d.weekday() >= 5,
                "holiday": holiday_names.get(d),
                "entries": day_entries,
                "total": sum((e.hours for e in day_entries), Decimal(0)),
            })
        weeks.append(row)

    return render_template(
        "employee/timesheet.html",
        entries=entries,
        total=services.total_hours(entries),
        weeks=weeks,
        year=year,
        month=month,
        prev=(prev_y, prev_m),
        next=(next_y, next_m),
        delete_form=CancelForm(),
    )


def _entry_data(form: TimeEntryForm) -> TimeEntryData:
    return TimeEntryData(
        work_date=form.work_date.data,
        start_time=form.start_time.data,
        end_time=form.end_time.data,
        break_minutes=form.break_minutes.data or 0,
        work_type=WorkType(form.work_type.data),
        note=form.note.data,
    )


# Usual working day, prefilled on a new entry; the employee can change all three.
# 08:30-17:00 with a 30 minute break gives 8 worked hours.
DEFAULT_START_TIME = time(8, 30)
DEFAULT_END_TIME = time(17, 0)
DEFAULT_BREAK_MINUTES = 30


@bp.route("/timesheet/new", methods=["GET", "POST"])
@login_required
def entry_new():
    form = TimeEntryForm()
    if request.method == "GET":
        # Optional ?date=YYYY-MM-DD preselects the day (used by the calendar).
        try:
            form.work_date.data = date.fromisoformat(request.args.get("date", ""))
        except ValueError:
            form.work_date.data = date.today()
        form.work_type.data = WorkType.OFFICE.value
        form.start_time.data = DEFAULT_START_TIME
        form.end_time.data = DEFAULT_END_TIME
        form.break_minutes.data = DEFAULT_BREAK_MINUTES
    if form.validate_on_submit():
        try:
            entry = TimeEntry(user_id=current_user.id)
            services.save_time_entry(entry, _entry_data(form), current_user)
            flash("Entry saved.", "success")
            return redirect(url_for("timesheet.month_view", year=entry.work_date.year, month=entry.work_date.month))
        except ValidationError as exc:
            flash(str(exc), "danger")
    return render_template("employee/entry_form.html", form=form, title="New entry")


@bp.route("/timesheet/<int:entry_id>/edit", methods=["GET", "POST"])
@login_required
def entry_edit(entry_id: int):
    entry = db.get_or_404(TimeEntry, entry_id)
    if entry.user_id != current_user.id:
        abort(403)
    locked = services.employee_lock_reason(entry)
    if locked:
        flash(locked, "warning")
        return redirect(url_for("timesheet.month_view", year=entry.work_date.year, month=entry.work_date.month))
    form = TimeEntryForm(obj=entry)
    if request.method == "GET":
        form.work_type.data = entry.work_type.value
    if form.validate_on_submit():
        try:
            services.save_time_entry(entry, _entry_data(form), current_user)
            flash("Entry updated.", "success")
            return redirect(url_for("timesheet.month_view", year=entry.work_date.year, month=entry.work_date.month))
        except ValidationError as exc:
            flash(str(exc), "danger")
    return render_template("employee/entry_form.html", form=form, title="Edit entry")


@bp.route("/timesheet/<int:entry_id>/delete", methods=["POST"])
@login_required
def entry_delete(entry_id: int):
    entry = db.get_or_404(TimeEntry, entry_id)
    if entry.user_id != current_user.id:
        abort(403)
    year, month = entry.work_date.year, entry.work_date.month
    try:
        services.delete_time_entry(entry, current_user)
        flash("Entry deleted.", "info")
    except ValidationError as exc:
        flash(str(exc), "warning")
    return redirect(url_for("timesheet.month_view", year=year, month=month))


# --------------------------------------------------------------------------- #
# Leave requests
# --------------------------------------------------------------------------- #
@bp.route("/leave/")
@login_required
def leave_list():
    requests_ = (
        LeaveRequest.query.filter_by(user_id=current_user.id)
        .order_by(LeaveRequest.start_date.desc())
        .all()
    )
    year = date.today().year
    return render_template(
        "employee/leave_list.html",
        requests=requests_,
        balance=services.vacation_balance(current_user, year),
        year=year,
        can_cancel=services.can_owner_cancel,
    )


@bp.route("/leave/new", methods=["GET", "POST"])
@login_required
def leave_new():
    form = LeaveRequestForm()
    if form.validate_on_submit():
        try:
            services.create_leave_request(
                current_user,
                LeaveType(form.leave_type.data),
                form.start_date.data,
                form.end_date.data,
                form.note.data,
            )
            flash("Request submitted to the administrators.", "success")
            return redirect(url_for("timesheet.leave_list"))
        except ValidationError as exc:
            flash(str(exc), "danger")
    return render_template("employee/leave_form.html", form=form)


@bp.route("/leave/<int:req_id>/cancel", methods=["POST"])
@login_required
def leave_cancel(req_id: int):
    req = db.get_or_404(LeaveRequest, req_id)
    try:
        services.cancel_leave_request(req, current_user)
        flash("Request cancelled.", "info")
    except ValidationError as exc:
        flash(str(exc), "danger")
    return redirect(url_for("timesheet.leave_list"))


# --------------------------------------------------------------------------- #
# Notifications
# --------------------------------------------------------------------------- #
@bp.route("/notifications/")
@login_required
def notifications():
    items = (
        Notification.query.filter_by(user_id=current_user.id)
        .order_by(Notification.created_at.desc())
        .limit(200)
        .all()
    )
    return render_template("employee/notifications.html", items=items, form=CancelForm())


@bp.route("/notifications/read-all", methods=["POST"])
@login_required
def notifications_read_all():
    Notification.query.filter_by(user_id=current_user.id, is_read=False).update({"is_read": True})
    db.session.commit()
    return redirect(request.referrer or url_for("timesheet.notifications"))


@bp.route("/notifications/<int:note_id>/open", methods=["POST"])
@login_required
def notification_open(note_id: int):
    note = db.get_or_404(Notification, note_id)
    if note.user_id != current_user.id:
        abort(403)
    note.is_read = True
    db.session.commit()
    target = note.link or url_for("timesheet.notifications")
    # Links are internal paths; guard against absolute URLs anyway.
    if not target.startswith("/") or target.startswith("//"):
        target = url_for("timesheet.notifications")
    return redirect(target)


# --------------------------------------------------------------------------- #
# Profile
# --------------------------------------------------------------------------- #
@bp.route("/profile/password", methods=["GET", "POST"])
@login_required
def change_password():
    form = ChangePasswordForm()
    if form.validate_on_submit():
        if not current_user.check_password(form.current_password.data):
            flash("The current password is incorrect.", "danger")
        else:
            current_user.set_password(form.new_password.data)
            db.session.commit()
            flash("Password changed.", "success")
            return redirect(url_for("timesheet.index"))
    return render_template("employee/change_password.html", form=form)
