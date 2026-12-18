"""Administrator pages: approvals, attendance overview, edits, reports, users, export."""
from __future__ import annotations

from datetime import date

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    send_file,
    url_for,
)
from flask_login import current_user

from .. import exports, services
from ..extensions import db
from ..forms import CancelForm, DecisionForm, TimeEntryForm, UserForm
from ..models import (
    LeaveRequest,
    LeaveStatus,
    Role,
    TimeEntry,
    TimeEntryAudit,
    User,
    WorkType,
)
from ..services import TimeEntryData, ValidationError
from .helpers import admin_required, period_from_args, shift_month

bp = Blueprint("admin", __name__, url_prefix="/admin")


# --------------------------------------------------------------------------- #
# Dashboard & leave approvals
# --------------------------------------------------------------------------- #
@bp.route("/")
@admin_required
def dashboard():
    pending = (
        LeaveRequest.query.filter_by(status=LeaveStatus.PENDING)
        .order_by(LeaveRequest.created_at)
        .all()
    )
    return render_template("admin/dashboard.html", pending=pending, form=CancelForm())


@bp.route("/leave/")
@admin_required
def leave_list():
    status = request.args.get("status", "pending")
    query = LeaveRequest.query.order_by(LeaveRequest.start_date.desc())
    if status in {s.value for s in LeaveStatus}:
        query = query.filter(LeaveRequest.status == LeaveStatus(status))
    return render_template(
        "admin/leave_list.html",
        requests=query.limit(500).all(),
        status=status,
        statuses=LeaveStatus,
    )


@bp.route("/leave/<int:req_id>")
@admin_required
def leave_detail(req_id: int):
    req = db.get_or_404(LeaveRequest, req_id)
    # A request over New Year is charged to both years, so show both balances.
    balances = [
        (year, services.vacation_balance(req.user, year))
        for year in range(req.start_date.year, req.end_date.year + 1)
    ]
    return render_template(
        "admin/leave_detail.html",
        req=req,
        balances=balances,
        form=DecisionForm(),
    )


@bp.route("/leave/<int:req_id>/decide", methods=["POST"])
@admin_required
def leave_decide(req_id: int):
    req = db.get_or_404(LeaveRequest, req_id)
    form = DecisionForm()
    if not form.validate_on_submit():
        flash("Invalid form, please try again.", "danger")
        return redirect(url_for("admin.leave_detail", req_id=req.id))
    action = request.form.get("action")
    if action not in {"approve", "reject"}:
        abort(400)
    try:
        services.decide_leave_request(
            req, current_user, approve=action == "approve", decision_note=form.decision_note.data
        )
        flash("Request was " + ("approved." if action == "approve" else "rejected."), "success")
    except ValidationError as exc:
        flash(str(exc), "danger")
    return redirect(url_for("admin.leave_detail", req_id=req.id))


@bp.route("/leave/<int:req_id>/revoke", methods=["POST"])
@admin_required
def leave_revoke(req_id: int):
    """Cancel an already approved request (e.g. plans changed, approved by mistake)."""
    req = db.get_or_404(LeaveRequest, req_id)
    form = DecisionForm()
    if not form.validate_on_submit():
        flash("Invalid form, please try again.", "danger")
        return redirect(url_for("admin.leave_detail", req_id=req.id))
    try:
        services.revoke_leave_request(req, current_user, form.decision_note.data)
        flash("The approved request was cancelled and the employee notified.", "success")
    except ValidationError as exc:
        flash(str(exc), "danger")
    return redirect(url_for("admin.leave_detail", req_id=req.id))


# --------------------------------------------------------------------------- #
# Attendance overview & corrections
# --------------------------------------------------------------------------- #
@bp.route("/attendance/")
@admin_required
def attendance():
    year, month = period_from_args()
    user_id = request.args.get("user_id", type=int)
    users = User.query.order_by(User.full_name).all()

    query = TimeEntry.query.join(TimeEntry.user).filter(
        TimeEntry.work_date >= date(year, month, 1),
        TimeEntry.work_date < date(*shift_month(year, month, 1), 1),
    )
    if user_id:
        query = query.filter(TimeEntry.user_id == user_id)
    entries = query.order_by(TimeEntry.work_date, User.full_name, TimeEntry.start_time).all()

    prev_y, prev_m = shift_month(year, month, -1)
    next_y, next_m = shift_month(year, month, 1)
    return render_template(
        "admin/attendance.html",
        entries=entries,
        total=services.total_hours(entries),
        users=users,
        user_id=user_id,
        year=year,
        month=month,
        prev=(prev_y, prev_m),
        next=(next_y, next_m),
        delete_form=CancelForm(),
    )


@bp.route("/entries/<int:entry_id>/edit", methods=["GET", "POST"])
@admin_required
def entry_edit(entry_id: int):
    entry = db.get_or_404(TimeEntry, entry_id)
    form = TimeEntryForm(obj=entry)
    if request.method == "GET":
        form.work_type.data = entry.work_type.value
    if form.validate_on_submit():
        try:
            data = TimeEntryData(
                work_date=form.work_date.data,
                start_time=form.start_time.data,
                end_time=form.end_time.data,
                break_minutes=form.break_minutes.data or 0,
                work_type=WorkType(form.work_type.data),
                note=form.note.data,
            )
            services.save_time_entry(entry, data, current_user, as_admin=True)
            flash("Entry corrected.", "success")
            return redirect(url_for("admin.attendance", year=entry.work_date.year,
                                    month=entry.work_date.month, user_id=entry.user_id))
        except ValidationError as exc:
            flash(str(exc), "danger")
    return render_template(
        "admin/entry_edit.html",
        form=form,
        entry=entry,
        history=services.entry_history(entry.id),
        title=f"Correct entry – {entry.user.full_name}",
    )


@bp.route("/entries/<int:entry_id>/delete", methods=["POST"])
@admin_required
def entry_delete(entry_id: int):
    entry = db.get_or_404(TimeEntry, entry_id)
    year, month, user_id = entry.work_date.year, entry.work_date.month, entry.user_id
    services.delete_time_entry(entry, current_user, as_admin=True)
    flash("Entry deleted.", "info")
    return redirect(url_for("admin.attendance", year=year, month=month, user_id=user_id))


@bp.route("/changes/")
@admin_required
def changes():
    """History of attendance changes, including deleted entries."""
    user_id = request.args.get("user_id", type=int)
    query = TimeEntryAudit.query
    if user_id:
        query = query.filter(TimeEntryAudit.user_id == user_id)
    items = query.order_by(TimeEntryAudit.created_at.desc(), TimeEntryAudit.id.desc()).limit(300).all()
    return render_template(
        "admin/changes.html",
        items=items,
        users=User.query.order_by(User.full_name).all(),
        user_id=user_id,
    )


# --------------------------------------------------------------------------- #
# Reports & export
# --------------------------------------------------------------------------- #
@bp.route("/reports/")
@admin_required
def reports():
    year, month = period_from_args()
    kind = request.args.get("kind", "monthly")
    if kind == "yearly":
        rows = services.yearly_report(year)
    else:
        kind = "monthly"
        rows = services.monthly_report(year, month)
    prev_y, prev_m = shift_month(year, month, -1)
    next_y, next_m = shift_month(year, month, 1)
    return render_template(
        "admin/reports.html",
        rows=rows,
        kind=kind,
        year=year,
        month=month,
        prev=(prev_y, prev_m),
        next=(next_y, next_m),
        work_types=list(WorkType),
    )


@bp.route("/export")
@admin_required
def export_xlsx():
    year, month = period_from_args()
    buf = exports.build_workbook(year, month)
    return send_file(
        buf,
        as_attachment=True,
        download_name=f"attendance-{year}-{month:02d}.xlsx",
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


# --------------------------------------------------------------------------- #
# Users
# --------------------------------------------------------------------------- #
@bp.route("/users/")
@admin_required
def users():
    items = User.query.order_by(User.full_name).all()
    return render_template("admin/users.html", users=items, form=CancelForm())


@bp.route("/users/new", methods=["GET", "POST"])
@admin_required
def user_new():
    form = UserForm()
    if request.method == "GET":
        form.vacation_days_per_year.data = current_app.config["DEFAULT_VACATION_DAYS"]
        form.is_active_employee.data = True
    if form.validate_on_submit():
        if not form.password.data:
            flash("Please enter a password for the new user.", "danger")
        elif User.query.filter_by(email=form.email.data.lower().strip()).first():
            flash("A user with this e-mail already exists.", "danger")
        else:
            user = User(
                email=form.email.data.lower().strip(),
                full_name=form.full_name.data.strip(),
                role=Role(form.role.data),
                vacation_days_per_year=form.vacation_days_per_year.data,
                is_active_employee=form.is_active_employee.data,
            )
            user.set_password(form.password.data)
            db.session.add(user)
            db.session.commit()
            flash("User created.", "success")
            return redirect(url_for("admin.users"))
    return render_template("admin/user_form.html", form=form, title="New user")


@bp.route("/users/<int:user_id>/edit", methods=["GET", "POST"])
@admin_required
def user_edit(user_id: int):
    user = db.get_or_404(User, user_id)
    form = UserForm(obj=user)
    if request.method == "GET":
        form.role.data = user.role.value
        form.is_active_employee.data = user.is_active_employee
    if form.validate_on_submit():
        email = form.email.data.lower().strip()
        clash = User.query.filter(User.email == email, User.id != user.id).first()
        demoting_self = user.id == current_user.id and Role(form.role.data) != Role.ADMIN
        deactivating_self = user.id == current_user.id and not form.is_active_employee.data
        if clash:
            flash("Another user already uses this e-mail.", "danger")
        elif demoting_self or deactivating_self:
            flash("You cannot remove your own administrator role or deactivate yourself.", "danger")
        else:
            user.email = email
            user.full_name = form.full_name.data.strip()
            user.role = Role(form.role.data)
            user.vacation_days_per_year = form.vacation_days_per_year.data
            user.is_active_employee = form.is_active_employee.data
            if form.password.data:
                user.set_password(form.password.data)
            db.session.commit()
            flash("User saved.", "success")
            return redirect(url_for("admin.users"))
    return render_template("admin/user_form.html", form=form, title=f"Edit – {user.full_name}")

