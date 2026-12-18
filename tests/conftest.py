import pytest

from app import create_app
from app.config import TestConfig
from app.extensions import db
from app.models import Role, User


@pytest.fixture()
def app():
    app = create_app(TestConfig)
    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()
        db.drop_all()


@pytest.fixture()
def client(app):
    return app.test_client()


def make_user(email, name="Test User", role=Role.EMPLOYEE, password="password1234", vacation=20):
    user = User(email=email, full_name=name, role=role, vacation_days_per_year=vacation)
    user.set_password(password)
    db.session.add(user)
    db.session.commit()
    return user


@pytest.fixture()
def employee(app):
    return make_user("emp@example.com", "Employee")


@pytest.fixture()
def admin(app):
    return make_user("admin@example.com", "Admin", role=Role.ADMIN)


@pytest.fixture()
def admin2(app):
    return make_user("admin2@example.com", "Admin Dva", role=Role.ADMIN)


def login(client, email, password="password1234"):
    return client.post("/auth/login", data={"email": email, "password": password}, follow_redirects=False)
