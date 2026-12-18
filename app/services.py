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
from sqlalchemy import extract, func, or_

from .extensions import db
from .models import (
    LeaveRequest,
    LeaveStatus,
    LeaveType,
    Notification,
    Role,
    TimeEntry,
    TimeEntryAudit,
    User,
    WorkType,
    compute_hours,
    utcnow,
)

log = logging.getLogger(__name__)


# Dates outside these limits are typing mistakes: the UI cannot show them and very
# long ranges are expensive to count.
MIN_DATE = date(2000, 1, 1)
LEAVE_MAX_DAYS_AHEAD = 730
LEAVE_MAX_SPAN_DAYS = 366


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
    if data.work_date < MIN_DATE:
        raise ValidationError(f"The date cannot be earlier than {MIN_DATE:%d.%m.%Y}.")
    return compute_hours(data.start_time, data.end_time, data.break_minutes)


def apply_time_entry(entry: TimeEntry, data: TimeEntryData) -> TimeEntry:
    hours = validate_time_entry(data)  # before touching the entry
    entry.work_date = data.work_date
    entry.start_time = data.start_time
    entry.end_time = data.end_time
    entry.break_minutes = data.break_minutes
    entry.work_type = data.work_type
    entry.note = (data.note or "").strip() or None
    entry.hours = Decimal(str(hours))
    return entry


def is_month_closed(day: date, today: date | None = None) -> bool:
    """True once the lock day of the following month has passed (TIMESHEET_LOCK_DAY)."""
    lock_day = current_app.config.get("TIMESHEET_LOCK_DAY", 0)
    if not lock_day:
        return False
    today = today or date.today()
    next_month = date(day.year + (day.month == 12), day.month % 12 + 1, 1)
    return today > next_month.replace(day=min(max(lock_day, 1), 28))


def employee_lock_reason(entry: TimeEntry | None, new_date: date | None = None) -> str | None:
    """Why the owner may not add/change/delete this entry, or None when allowed."""
    if entry is not None and entry.edited_by_admin_id:
        return (
            "This entry was corrected by an administrator and can no longer be changed. "
            "Please contact an administrator."
        )
    days = [entry.work_date if entry is not None else None, new_date]
    for day in days:
        if day is not None and is_month_closed(day):
            return (
                f"Attendance for {day:%m/%Y} is already closed. "
                "Please contact an administrator."
            )
    return None


def describe_entry(entry: TimeEntry) -> str:
    text = (
        f"{entry.work_date:%d.%m.%Y} {entry.start_time:%H:%M}–{entry.end_time:%H:%M}, "
        f"break {entry.break_minutes} min, {entry.work_type.label}, {entry.hours:.2f} h"
    )
    if entry.note:
        text += f", note: {entry.note}"
    return text


def _log_entry_change(entry: TimeEntry, actor: User, action: str, before: str | None) -> None:
    db.session.add(
        TimeEntryAudit(
            entry_id=entry.id,
            user_id=entry.user_id,
            actor_id=actor.id,
            action=action,
            before=before,
            after=None if action == "deleted" else describe_entry(entry),
        )
    )


def save_time_entry(
    entry: TimeEntry, data: TimeEntryData, actor: User, as_admin: bool = False
) -> TimeEntry:
    """Create or update an entry, enforce the employee locks and record the change."""
    is_new = entry.id is None
    if not as_admin:
        reason = employee_lock_reason(None if is_new else entry, data.work_date)
        if reason:
            raise ValidationError(reason)
    before = None if is_new else describe_entry(entry)
    apply_time_entry(entry, data)
    if as_admin and not is_new:
        entry.edited_by_admin_id = actor.id
    db.session.add(entry)
    db.session.flush()  # assigns entry.id for the history row
    _log_entry_change(entry, actor, "created" if is_new else "updated", before)
    db.session.commit()
    return entry


def delete_time_entry(entry: TimeEntry, actor: User, as_admin: bool = False) -> None:
    if not as_admin:
        reason = employee_lock_reason(entry)
        if reason:
            raise ValidationError(reason)
    _log_entry_change(entry, actor, "deleted", describe_entry(entry))
    db.session.delete(entry)
    db.session.commit()


def entry_history(entry_id: int) -> list[TimeEntryAudit]:
    return (
        TimeEntryAudit.query.filter_by(entry_id=entry_id)
        .order_by(TimeEntryAudit.created_at.desc(), TimeEntryAudit.id.desc())
        .all()
    )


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
            if current.year not in cal_cache:
                cal_cache[current.year] = holiday_calendar(current.year)
            if current not in cal_cache[current.year]:
                count += 1
        current += timedelta(days=1)
    return count


def working_days_in_year(start: date, end: date, year: int) -> int:
    """Working days of the period [start, end] that fall into the given calendar year."""
    return count_working_days(max(start, date(year, 1, 1)), min(end, date(year, 12, 31)))


def leave_days_in_year(req: LeaveRequest, year: int) -> int:
    """Part of a request that belongs to `year` (a request may span New Year)."""
    if req.start_date.year == req.end_date.year:
        return req.working_days if req.start_date.year == year else 0
    return working_days_in_year(req.start_date, req.end_date, year)


def _vacation_days(user: User, year: int, statuses: list[LeaveStatus]) -> int:
    reqs = LeaveRequest.query.filter(
        LeaveRequest.user_id == user.id,
        LeaveRequest.leave_type == LeaveType.VACATION,
        LeaveRequest.status.in_(statuses),
        LeaveRequest.start_date <= date(year, 12, 31),
        LeaveRequest.end_date >= date(year, 1, 1),
    ).all()
    return sum(leave_days_in_year(r, year) for r in reqs)


def vacation_used_days(user: User, year: int) -> int:
    """Approved vacation working days already taken/booked in the given year."""
    return _vacation_days(user, year, [LeaveStatus.APPROVED])


def vacation_reserved_days(user: User, year: int) -> int:
    """Approved + pending vacation days (what is not available for new requests)."""
    return _vacation_days(user, year, [LeaveStatus.APPROVED, LeaveStatus.PENDING])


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
    if start < MIN_DATE:
        raise ValidationError(f"The 'from' date cannot be earlier than {MIN_DATE:%d.%m.%Y}.")
    if end > date.today() + timedelta(days=LEAVE_MAX_DAYS_AHEAD):
        raise ValidationError("The 'to' date is too far in the future (at most two years ahead).")
    if (end - start).days >= LEAVE_MAX_SPAN_DAYS:
        raise ValidationError("A single request cannot be longer than one year.")
    working_days = count_working_days(start, end)
    if working_days == 0:
        raise ValidationError("The selected period contains no working days.")
    if _overlapping_leave(user, start, end):
        raise ValidationError("There is already another absence request for the selected period.")
    if leave_type == LeaveType.VACATION:
        # Each calendar year is charged only for the days that fall into it.
        for year in range(start.year, end.year + 1):
            needed = working_days_in_year(start, end, year)
            remaining = vacation_balance(user, year)["remaining"]
            if needed > remaining:
                raise ValidationError(
                    f"Not enough vacation days in {year}: {remaining} left, "
                    f"you requested {needed}."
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


def can_owner_cancel(req: LeaveRequest, today: date | None = None) -> bool:
    """Owners may cancel pending requests and approved ones that have not started yet."""
    if req.status == LeaveStatus.PENDING:
        return True
    return req.status == LeaveStatus.APPROVED and req.start_date > (today or date.today())


def cancel_leave_request(req: LeaveRequest, user: User) -> None:
    if req.user_id != user.id:
        raise ValidationError("You are not allowed to cancel this request.")
    if not can_owner_cancel(req):
        raise ValidationError(
            "Only pending requests, or approved ones that have not started yet, can be "
            "cancelled. Please contact an administrator."
        )
    was_approved = req.status == LeaveStatus.APPROVED
    req.status = LeaveStatus.CANCELLED
    if was_approved:
        for admin in active_admins():
            notify(
                admin,
                f"{user.full_name} cancelled an approved absence: {req.leave_type_label}, "
                f"{req.start_date:%d.%m.%Y}–{req.end_date:%d.%m.%Y}.",
                link=f"/admin/leave/{req.id}",
            )
    db.session.commit()


def revoke_leave_request(req: LeaveRequest, admin: User, note: str | None) -> None:
    """An administrator cancels an already approved request; the days are returned."""
    if admin.role != Role.ADMIN:
        raise ValidationError("Only an administrator can cancel approved requests.")
    if req.status != LeaveStatus.APPROVED:
        raise ValidationError("Only approved requests can be cancelled here.")
    req.status = LeaveStatus.CANCELLED
    req.decided_by = admin
    req.decided_at = utcnow()
    req.decision_note = (note or "").strip() or None
    notify(
        req.user,
        f"Your approved request ({req.leave_type_label}, {req.start_date:%d.%m.%Y}–"
        f"{req.end_date:%d.%m.%Y}) was cancelled by an administrator.",
        link="/leave/",
        send_email=True,
    )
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
            for year in range(req.start_date.year, req.end_date.year + 1):
                balance = vacation_balance(req.user, year)
                # The request itself is part of "pending", so it is already reserved.
                if balance["approved"] + leave_days_in_year(req, year) > balance["total"]:
                    raise ValidationError(
                        "The employee does not have enough vacation days "
                        f"in {year} to approve this request."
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
    """Per-user totals for a month: hours by work type and leave days.

    Deactivated users are kept as long as they have entries in the month.
    """
    first = date(year, month, 1)
    after = date(year + (month == 12), month % 12 + 1, 1)
    with_entries = db.session.query(TimeEntry.user_id).filter(
        TimeEntry.work_date >= first, TimeEntry.work_date < after
    )
    users = (
        User.query.filter(or_(User.is_active_employee.is_(True), User.id.in_(with_entries)))
        .order_by(User.full_name)
        .all()
    )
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
    """Per-user totals for a year. Deactivated users stay while they have data in it."""
    first, last = date(year, 1, 1), date(year, 12, 31)
    with_entries = db.session.query(TimeEntry.user_id).filter(
        TimeEntry.work_date >= first, TimeEntry.work_date <= last
    )
    approved_leave = LeaveRequest.query.filter(
        LeaveRequest.status == LeaveStatus.APPROVED,
        LeaveRequest.start_date <= last,
        LeaveRequest.end_date >= first,
    ).all()
    leave_by_user: dict[int, int] = defaultdict(int)
    for req in approved_leave:
        leave_by_user[req.user_id] += leave_days_in_year(req, year)
    users = (
        User.query.filter(
            or_(
                User.is_active_employee.is_(True),
                User.id.in_(with_entries),
                User.id.in_(list(leave_by_user)),
            )
        )
        .order_by(User.full_name)
        .all()
    )
    rows = []
    for user in users:
        hours = (
            db.session.query(func.coalesce(func.sum(TimeEntry.hours), 0))
            .filter(TimeEntry.user_id == user.id, extract("year", TimeEntry.work_date) == year)
            .scalar()
        )
        leave_days = leave_by_user.get(user.id, 0)
        rows.append(
            {
                "user": user,
                "hours": Decimal(hours),
                "vacation": vacation_balance(user, year),
                "leave_days": int(leave_days),
            }
        )
    return rows
