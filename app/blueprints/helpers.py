"""Small helpers shared by the blueprints."""
from __future__ import annotations

from datetime import date
from functools import wraps

from flask import abort, request
from flask_login import current_user, login_required


def shift_month(year: int, month: int, delta: int) -> tuple[int, int]:
    total = year * 12 + (month - 1) + delta
    return total // 12, total % 12 + 1


def period_from_args(default: date | None = None) -> tuple[int, int]:
    """Read ?year=&month= from the query string, falling back to today's month."""
    today = default or date.today()
    try:
        year = int(request.args.get("year", today.year))
        month = int(request.args.get("month", today.month))
    except ValueError:
        abort(400)
    if not (1 <= month <= 12) or not (2000 <= year <= 2100):
        abort(400)
    return year, month


def admin_required(view):
    """Requires a logged-in user with the admin role."""

    @wraps(view)
    @login_required
    def wrapper(*args, **kwargs):
        if not current_user.is_admin:
            abort(403)
        return view(*args, **kwargs)

    return wrapper
