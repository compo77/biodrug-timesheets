from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required, login_user, logout_user

from ..forms import LoginForm
from ..models import User

bp = Blueprint("auth", __name__, url_prefix="/auth")


@bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("timesheet.index"))
    form = LoginForm()
    if form.validate_on_submit():
        user = User.query.filter(User.email == form.email.data.lower().strip()).first()
        if user and user.check_password(form.password.data) and user.is_active:
            login_user(user, remember=False)
            next_url = request.args.get("next")
            # Only allow relative redirects to avoid open-redirect issues.
            if not next_url or not next_url.startswith("/") or next_url.startswith("//"):
                next_url = url_for("timesheet.index")
            return redirect(next_url)
        flash("Wrong e-mail or password, or the account is deactivated.", "danger")
    return render_template("auth/login.html", form=form)


@bp.route("/logout", methods=["POST"])
@login_required
def logout():
    logout_user()
    flash("You have been logged out.", "info")
    return redirect(url_for("auth.login"))
