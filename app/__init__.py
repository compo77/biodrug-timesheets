"""Application factory."""
from __future__ import annotations

from pathlib import Path

from flask import Flask, render_template
from flask_login import current_user

from .config import Config
from .extensions import csrf, db, login_manager


def create_app(config_object: type | None = None) -> Flask:
    app = Flask(__name__, instance_relative_config=False)
    app.config.from_object(config_object or Config)

    # Make sure the SQLite folder exists when using the default URL.
    if app.config["SQLALCHEMY_DATABASE_URI"].startswith("sqlite:///"):
        Path(app.config["SQLALCHEMY_DATABASE_URI"].removeprefix("sqlite:///")).parent.mkdir(
            parents=True, exist_ok=True
        )

    db.init_app(app)
    login_manager.init_app(app)
    csrf.init_app(app)

    from .models import User  # noqa: WPS433 (import needed for the loader)

    @login_manager.user_loader
    def load_user(user_id: str):
        return db.session.get(User, int(user_id))

    from .blueprints import admin, auth, employee

    app.register_blueprint(auth.bp)
    app.register_blueprint(employee.bp)
    app.register_blueprint(admin.bp)

    from . import cli

    cli.register(app)

    @app.context_processor
    def inject_globals():
        ctx = {"company_name": app.config["COMPANY_NAME"]}
        if current_user.is_authenticated:
            from .models import LeaveRequest, LeaveStatus, Notification

            ctx["unread_count"] = Notification.query.filter_by(
                user_id=current_user.id, is_read=False
            ).count()
            ctx["pending_leave_count"] = (
                LeaveRequest.query.filter_by(status=LeaveStatus.PENDING).count()
                if current_user.is_admin
                else 0
            )
        return ctx

    @app.after_request
    def security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        return response

    @app.errorhandler(403)
    def forbidden(_e):
        return render_template("error.html", code=403, message="You do not have permission to access this page."), 403

    @app.errorhandler(404)
    def not_found(_e):
        return render_template("error.html", code=404, message="This page does not exist."), 404

    @app.errorhandler(400)
    def bad_request(_e):
        return render_template("error.html", code=400, message="Invalid request."), 400

    @app.get("/healthz")
    def healthz():
        return {"status": "ok"}

    # Create tables automatically for the default setup (handy for Docker / first run).
    # Tests create their own schema, so skip it when TESTING is on.
    if not app.config.get("TESTING"):
        with app.app_context():
            db.create_all()

    return app
