"""Business logic: working days, leave balance, notifications, reports.

Kept free of request/response handling so it can be unit tested directly.
"""
from __future__ import annotations

import logging
import smtplib
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from email.message import EmailMessage

import holidays as holidays_lib
from flask import current_app
from sqlalchemy import extract, func

from .extensions import db
from .models import (
    LeaveRequest,
    LeaveStatus,
    LeaveType,
    Notification,
    Role,
    TimeEntry,
    User,
    WorkType,
    compute_hours,
    utcnow,
)

log = logging.getLogger(__name__)


class ValidationError(ValueError):
    """Raised for user-facing validation problems."""


# --------------------------------------------------------------------------- #
# Time entries
# --------------------------------------------------------------------------- #
@dataclass
class TimeEntryData:
    work_date: date
    start_time: object  # datetime.time
    end_time: object
    break_minutes: int
    work_type: WorkType
    note: str | None = None


def validate_time_entry(data: TimeEntryData) -> float:
    """Check the entry and return computed hours. Raises ValidationError."""
    if data.end_time <= data.start_time:
        raise ValidationError("End time must be later than start time.")
    if data.break_minutes < 0:
        raise ValidationError("Break cannot be negative.")
    duration = (data.end_time.hour * 60 + data.end_time.minute) - (
        data.start_time.hour * 60 + data.start_time.minute
    )
    if data.break_minutes >= duration:
        raise ValidationError("Break is longer than the worked interval.")
    if data.work_date > date.today() + timedelta(days=1):
        raise ValidationError("Hours cannot be entered for a future date.")
    return compute_hours(data.start_time, data.end_time, data.break_minutes)


def apply_time_entry(entry: TimeEntry, data: TimeEntryData) -> TimeEntry:
    entry.work_date = data.work_date
    entry.start_time = data.start_time
    entry.end_time = data.end_time
    entry.break_minutes = data.break_minutes
    entry.work_type = data.work_type
    entry.note = (data.note or "").strip() or None
    entry.hours = Decimal(str(validate_time_entry(data)))
    return entry


def month_entries(user: User, year: int, month: int) -> list[TimeEntry]:
    return (
        TimeEntry.query.filter(
            TimeEntry.user_id == user.id,
            extract("year", TimeEntry.work_date) == year,
            extract("month", TimeEntry.work_date) == month,
        )
        .order_by(TimeEntry.work_date, TimeEntry.start_time)
        .all()
    )


def total_hours(entries: list[TimeEntry]) -> Decimal:
    return sum((e.hours for e in entries), Decimal(0))


# --------------------------------------------------------------------------- #
# Working days & leave
# --------------------------------------------------------------------------- #
def holiday_calendar(year: int) -> holidays_lib.HolidayBase:
    country = current_app.config["COUNTRY_HOLIDAYS"]
    return holidays_lib.country_holidays(country, years=year, language="en_US")


def count_working_days(start: date, end: date) -> int:
    """Mon–Fri days in [start, end] excluding public holidays."""
    if end < start:
        return 0
    cal_cache: dict[int, holidays_lib.HolidayBase] = {}
    count = 0
    current = start
    while current <= end:
        if current.weekday() < 5:
            cal = cal_cache.setdefault(current.year, holiday_calendar(current.year))
            if current not in cal:
                count += 1
        current += timedelta(days=1)
    return count


def vacation_used_days(user: User, year: int) -> int:
    """Approved vacation working days already taken/booked in the given year."""
    approved = LeaveRequest.query.filter(
        LeaveRequest.user_id == user.id,
        LeaveRequest.leave_type == LeaveType.VACATION,
        LeaveRequest.status == LeaveStatus.APPROVED,
        extract("year", LeaveRequest.start_date) == year,
    ).all()
    return sum(r.working_days for r in approved)


def vacation_reserved_days(user: User, year: int) -> int:
    """Approved + pending vacation days (what is not available for new requests)."""
    reqs = LeaveRequest.query.filter(
        LeaveRequest.user_id == user.id,
        LeaveRequest.leave_type == LeaveType.VACATION,
        LeaveRequest.status.in_([LeaveStatus.APPROVED, LeaveStatus.PENDING]),
        extract("year", LeaveRequest.start_date) == year,
    ).all()
    return sum(r.working_days for r in reqs)


def vacation_balance(user: User, year: int) -> dict[str, int]:
    total = user.vacation_days_per_year
    approved = vacation_used_days(user, year)
    reserved = vacation_reserved_days(user, year)
    return {
        "total": total,
        "approved": approved,
        "pending": reserved - approved,
        "remaining": total - reserved,
    }


def _overlapping_leave(user: User, start: date, end: date, exclude_id: int | None = None):
    q = LeaveRequest.query.filter(
        LeaveRequest.user_id == user.id,
        LeaveRequest.status.in_([LeaveStatus.PENDING, LeaveStatus.APPROVED]),
        LeaveRequest.start_date <= end,
        LeaveRequest.end_date >= start,
    )
    if exclude_id is not None:
        q = q.filter(LeaveRequest.id != exclude_id)
    return q.first()


def create_leave_request(
    user: User, leave_type: LeaveType, start: date, end: date, note: str | None
) -> LeaveRequest:
    if end < start:
        raise ValidationError("The 'to' date cannot be earlier than the 'from' date.")
    working_days = count_working_days(start, end)
    if working_days == 0:
        raise ValidationError("The selected period contains no working days.")
    if _overlapping_leave(user, start, end):
        raise ValidationError("There is already another absence request for the selected period.")
    if leave_type == LeaveType.VACATION:
        balance = vacation_balance(user, start.year)
        if working_days > balance["remaining"]:
            raise ValidationError(
                f"Not enough vacation days: {balance['remaining']} left, "
                f"you requested {working_days}."
            )

    req = LeaveRequest(
        user=user,
        leave_type=leave_type,
        start_date=start,
        end_date=end,
        working_days=working_days,
        note=(note or "").strip() or None,
        status=LeaveStatus.PENDING,
    )
    db.session.add(req)
    db.session.flush()

    for admin in active_admins():
        notify(
            admin,
            f"New absence request: {user.full_name} – {req.leave_type_label}, "
            f"{start:%d.%m.%Y}–{end:%d.%m.%Y} ({working_days} working days).",
            link=f"/admin/leave/{req.id}",
        )
    db.session.commit()
    return req


def cancel_leave_request(req: LeaveRequest, user: User) -> None:
    if req.user_id != user.id:
        raise ValidationError("You are not allowed to cancel this request.")
    if req.status != LeaveStatus.PENDING:
        raise ValidationError("Only requests that are pending approval can be cancelled.")
    req.status = LeaveStatus.CANCELLED
    db.session.commit()


def decide_leave_request(
    req: LeaveRequest, admin: User, approve: bool, decision_note: str | None
) -> None:
    if admin.role != Role.ADMIN:
        raise ValidationError("Only an administrator can decide on requests.")
    if req.status != LeaveStatus.PENDING:
        raise ValidationError("This request has already been processed.")

    if approve:
        if _overlapping_leave(req.user, req.start_date, req.end_date, exclude_id=req.id):
            raise ValidationError("The request overlaps with another approved absence.")
        if req.leave_type == LeaveType.VACATION:
            balance = vacation_balance(req.user, req.start_date.year)
            # The request itself is part of "pending", so it is already reserved.
            if balance["approved"] + req.working_days > balance["total"]:
                raise ValidationError(
                    "The employee does not have enough vacation days to approve this request."
                )

    req.status = LeaveStatus.APPROVED if approve else LeaveStatus.REJECTED
    req.decided_by = admin
    req.decided_at = utcnow()
    req.decision_note = (decision_note or "").strip() or None

    verdict = "approved" if approve else "rejected"
    notify(
        req.user,
        f"Your request ({req.leave_type_label}, {req.start_date:%d.%m.%Y}–"
        f"{req.end_date:%d.%m.%Y}) was {verdict}.",
        link="/leave/",
        send_email=True,
    )
    db.session.commit()


# --------------------------------------------------------------------------- #
# Notifications
# --------------------------------------------------------------------------- #
def active_admins() -> list[User]:
    return User.query.filter_by(role=Role.ADMIN, is_active_employee=True).all()


def notify(user: User, message: str, link: str | None = None, send_email: bool = False) -> None:
    db.session.add(Notification(user=user, message=message, link=link))
    if send_email:
        _send_email(user.email, "Timesheets: " + message[:80], message)


def _send_email(to: str, subject: str, body: str) -> None:
    cfg = current_app.config
    if not cfg["MAIL_SERVER"]:
        log.info("E-mail (not sent, MAIL_SERVER not set) to %s: %s", to, body)
        return
    msg = EmailMessage()
    msg["From"] = cfg["MAIL_FROM"]
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(body)
    try:
        with smtplib.SMTP(cfg["MAIL_SERVER"], cfg["MAIL_PORT"], timeout=10) as smtp:
            if cfg["MAIL_USE_TLS"]:
                smtp.starttls()
            if cfg["MAIL_USERNAME"]:
                smtp.login(cfg["MAIL_USERNAME"], cfg["MAIL_PASSWORD"])
            smtp.send_message(msg)
    except (OSError, smtplib.SMTPException):
        # Never fail a business action because mail delivery failed.
        log.exception("Failed to send e-mail to %s", to)


# --------------------------------------------------------------------------- #
# Reports
# --------------------------------------------------------------------------- #
def monthly_report(year: int, month: int) -> list[dict]:
    """Per-user totals for a month: hours by work type and leave days."""
    users = User.query.filter_by(is_active_employee=True).order_by(User.full_name).all()
    rows = []
    for user in users:
        entries = month_entries(user, year, month)
        by_type: dict[WorkType, Decimal] = defaultdict(lambda: Decimal(0))
        for e in entries:
            by_type[e.work_type] += e.hours
        rows.append(
            {
                "user": user,
                "days_worked": len({e.work_date for e in entries}),
                "hours": total_hours(entries),
                "by_type": dict(by_type),
            }
        )
    return rows


def yearly_report(year: int) -> list[dict]:
    users = User.query.filter_by(is_active_employee=True).order_by(User.full_name).all()
    rows = []
    for user in users:
        hours = (
            db.session.query(func.coalesce(func.sum(TimeEntry.hours), 0))
            .filter(TimeEntry.user_id == user.id, extract("year", TimeEntry.work_date) == year)
            .scalar()
        )
        leave_days = (
            db.session.query(func.coalesce(func.sum(LeaveRequest.working_days), 0))
            .filter(
                LeaveRequest.user_id == user.id,
                LeaveRequest.status == LeaveStatus.APPROVED,
                extract("year", LeaveRequest.start_date) == year,
            )
            .scalar()
        )
        rows.append(
            {
                "user": user,
                "hours": Decimal(hours),
                "vacation": vacation_balance(user, year),
                "leave_days": int(leave_days),
            }
        )
    return rows
