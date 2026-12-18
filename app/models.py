"""Database models."""
from __future__ import annotations

import enum
from datetime import UTC, datetime, time

from flask_login import UserMixin
from sqlalchemy import Index
from werkzeug.security import check_password_hash, generate_password_hash

from .extensions import db


def utcnow() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


class Role(str, enum.Enum):
    EMPLOYEE = "employee"
    ADMIN = "admin"


class WorkType(str, enum.Enum):
    OFFICE = "office"
    HOME_OFFICE = "home_office"
    BUSINESS_TRIP = "business_trip"
    BLOOD_DONATION = "blood_donation"
    FUNERAL = "funeral"
    FAMILY_CARE = "family_care"  # family member care
    OTHER = "other"

    @property
    def label(self) -> str:
        return WORK_TYPE_LABELS[self]


WORK_TYPE_LABELS = {
    WorkType.OFFICE: "Office",
    WorkType.HOME_OFFICE: "Home office",
    WorkType.BUSINESS_TRIP: "Business trip",
    WorkType.BLOOD_DONATION: "Blood donation",
    WorkType.FUNERAL: "Funeral",
    WorkType.FAMILY_CARE: "Family member care (caregiver leave)",
    WorkType.OTHER: "Other",
}


class LeaveType(str, enum.Enum):
    VACATION = "vacation"
    DOCTOR = "doctor"  # doctor's appointment / medical examination
    SICK_LEAVE = "sick_leave"  # sick leave (PN)
    FAMILY_CARE = "family_care"  # family member care
    UNPAID = "unpaid"
    OTHER = "other"

    @property
    def label(self) -> str:
        return LEAVE_TYPE_LABELS[self]


LEAVE_TYPE_LABELS = {
    LeaveType.VACATION: "Vacation",
    LeaveType.DOCTOR: "Doctor's appointment",
    LeaveType.SICK_LEAVE: "Sick leave",
    LeaveType.FAMILY_CARE: "Family member care (caregiver leave)",
    LeaveType.UNPAID: "Unpaid leave",
    LeaveType.OTHER: "Other leave",
}


class LeaveStatus(str, enum.Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    CANCELLED = "cancelled"

    @property
    def label(self) -> str:
        return {
            LeaveStatus.PENDING: "Pending approval",
            LeaveStatus.APPROVED: "Approved",
            LeaveStatus.REJECTED: "Rejected",
            LeaveStatus.CANCELLED: "Cancelled",
        }[self]


class User(UserMixin, db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(255), unique=True, nullable=False, index=True)
    full_name = db.Column(db.String(120), nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.Enum(Role), nullable=False, default=Role.EMPLOYEE)
    is_active_employee = db.Column("is_active", db.Boolean, nullable=False, default=True)
    vacation_days_per_year = db.Column(db.Integer, nullable=False, default=20)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    time_entries = db.relationship(
        "TimeEntry", back_populates="user", cascade="all, delete-orphan",
        foreign_keys="TimeEntry.user_id",
    )
    leave_requests = db.relationship(
        "LeaveRequest", back_populates="user", cascade="all, delete-orphan",
        foreign_keys="LeaveRequest.user_id",
    )

    # Flask-Login expects `is_active` as a property.
    @property
    def is_active(self) -> bool:  # type: ignore[override]
        return self.is_active_employee

    @property
    def is_admin(self) -> bool:
        return self.role == Role.ADMIN

    def set_password(self, password: str) -> None:
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)

    def __repr__(self) -> str:
        return f"<User {self.email}>"


class TimeEntry(db.Model):
    __tablename__ = "time_entries"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    work_date = db.Column(db.Date, nullable=False, index=True)
    start_time = db.Column(db.Time, nullable=False)
    end_time = db.Column(db.Time, nullable=False)
    break_minutes = db.Column(db.Integer, nullable=False, default=0)
    work_type = db.Column(db.Enum(WorkType), nullable=False, default=WorkType.OFFICE)
    note = db.Column(db.String(500), nullable=True)
    # Hours are stored (computed on save) so reports stay consistent even if
    # rounding rules change later; recomputed whenever times change.
    hours = db.Column(db.Numeric(5, 2), nullable=False, default=0)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)
    # Set when an admin changes the entry, so the change is visible.
    edited_by_admin_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)

    user = db.relationship("User", back_populates="time_entries", foreign_keys=[user_id])

    __table_args__ = (Index("ix_time_entries_user_date", "user_id", "work_date"),)

    @property
    def work_type_label(self) -> str:
        return self.work_type.label


class TimeEntryAudit(db.Model):
    """Append-only history of attendance changes (who changed what and when)."""

    __tablename__ = "time_entry_audit"

    id = db.Column(db.Integer, primary_key=True)
    # No foreign key on purpose: the history must survive deletion of the entry.
    entry_id = db.Column(db.Integer, nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    actor_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    action = db.Column(db.String(20), nullable=False)  # created / updated / deleted
    before = db.Column(db.String(700), nullable=True)
    after = db.Column(db.String(700), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow, index=True)

    user = db.relationship("User", foreign_keys=[user_id])
    actor = db.relationship("User", foreign_keys=[actor_id])


class LeaveRequest(db.Model):
    __tablename__ = "leave_requests"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    leave_type = db.Column(db.Enum(LeaveType), nullable=False)
    start_date = db.Column(db.Date, nullable=False)
    end_date = db.Column(db.Date, nullable=False)
    working_days = db.Column(db.Integer, nullable=False)
    note = db.Column(db.String(500), nullable=True)
    status = db.Column(db.Enum(LeaveStatus), nullable=False, default=LeaveStatus.PENDING, index=True)
    decided_by_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    decided_at = db.Column(db.DateTime, nullable=True)
    decision_note = db.Column(db.String(500), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    user = db.relationship("User", back_populates="leave_requests", foreign_keys=[user_id])
    decided_by = db.relationship("User", foreign_keys=[decided_by_id])

    @property
    def leave_type_label(self) -> str:
        return self.leave_type.label

    @property
    def status_label(self) -> str:
        return self.status.label


class Notification(db.Model):
    __tablename__ = "notifications"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    message = db.Column(db.String(500), nullable=False)
    link = db.Column(db.String(255), nullable=True)
    is_read = db.Column(db.Boolean, nullable=False, default=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    user = db.relationship("User")


def compute_hours(start: time, end: time, break_minutes: int) -> float:
    """Worked hours between start and end minus break, rounded to 2 decimals."""
    start_min = start.hour * 60 + start.minute
    end_min = end.hour * 60 + end.minute
    worked = end_min - start_min - break_minutes
    return round(worked / 60, 2)
