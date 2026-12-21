"""Flask CLI commands: database setup, first admin, demo data."""
from __future__ import annotations

import random
from datetime import date, time, timedelta

import click
from flask import Flask
from flask.cli import with_appcontext

from . import services
from .extensions import db
from .models import LeaveType, Role, TimeEntry, User, WorkType, compute_hours


def register(app: Flask) -> None:
    app.cli.add_command(init_db)
    app.cli.add_command(create_admin)
    app.cli.add_command(seed_demo)


@click.command("init-db")
@with_appcontext
def init_db():
    """Create all database tables (idempotent)."""
    db.create_all()
    click.echo("Database is ready.")


@click.command("create-admin")
@click.option("--email", prompt=True)
@click.option("--name", prompt="Full name")
@click.option("--password", prompt=True, hide_input=True, confirmation_prompt=True)
@with_appcontext
def create_admin(email: str, name: str, password: str):
    """Create (or promote) an administrator account."""
    if len(password) < 8:
        raise click.ClickException("Password must be at least 8 characters long.")
    email = email.lower().strip()
    user = User.query.filter_by(email=email).first()
    if user is None:
        user = User(email=email, full_name=name, vacation_days_per_year=20)
        db.session.add(user)
    user.full_name = name
    user.role = Role.ADMIN
    user.is_active_employee = True
    user.set_password(password)
    db.session.commit()
    click.echo(f"Administrator {email} is ready.")


def _next_working_day(day: date) -> date:
    """`day` itself if it is a working day, otherwise the first working day after it."""
    while services.count_working_days(day, day) == 0:
        day += timedelta(days=1)
    return day


@click.command("seed-demo")
@click.option("--employees", default=8, show_default=True, help="Number of demo employees.")
@with_appcontext
def seed_demo(employees: int):
    """Fill the database with demo users, time entries and leave (for local testing)."""
    if User.query.count():
        raise click.ClickException("The database already contains users. Demo data was not loaded.")
    rng = random.Random(42)
    admin = User(email="admin@example.com", full_name="Admin One", role=Role.ADMIN)
    admin.set_password("password1234")
    admin2 = User(email="admin2@example.com", full_name="Admin Two", role=Role.ADMIN)
    admin2.set_password("password1234")
    db.session.add_all([admin, admin2])
    staff = []
    for i in range(1, employees + 1):
        u = User(email=f"employee{i}@example.com", full_name=f"Employee {i}")
        u.set_password("password1234")
        staff.append(u)
    db.session.add_all(staff)
    db.session.commit()

    today = date.today()
    for user in staff:
        for back in range(1, 30):
            day = today - timedelta(days=back)
            if day.weekday() >= 5:
                continue
            start = time(rng.choice([7, 8, 9]), rng.choice([0, 15, 30]))
            end = time(start.hour + 8, start.minute)
            work_type = rng.choice([WorkType.OFFICE, WorkType.OFFICE, WorkType.HOME_OFFICE])
            db.session.add(
                TimeEntry(
                    user=user,
                    work_date=day,
                    start_time=start,
                    end_time=end,
                    break_minutes=30,
                    work_type=work_type,
                    hours=compute_hours(start, end, 30),
                )
            )
    db.session.commit()

    # Fixed offsets from today can land on a weekend or a public holiday, and a request
    # without a working day is rejected, so each request starts on a working day.
    vacation_start = _next_working_day(today + timedelta(days=14))
    services.create_leave_request(
        staff[0], LeaveType.VACATION, vacation_start, vacation_start + timedelta(days=4), "Family vacation"
    )
    doctor_day = _next_working_day(today + timedelta(days=3))
    services.create_leave_request(staff[1], LeaveType.DOCTOR, doctor_day, doctor_day, None)
    click.echo("Demo data created. Login password: password1234")
    click.echo("  admin@example.com / admin2@example.com / employee1@example.com ...")
