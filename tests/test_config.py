import pytest

import app as app_module
from app import create_app
from app.config import Config


def _config(tmp_path, key):
    class Cfg(Config):
        SECRET_KEY = key
        SQLALCHEMY_DATABASE_URI = f"sqlite:///{tmp_path / 'test.db'}"

    return Cfg


@pytest.mark.parametrize("key", ["change-me", "dev-only-change-me", "Change-Me", "short"])
def test_weak_secret_key_is_refused(tmp_path, key):
    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        create_app(_config(tmp_path, key))


def test_strong_secret_key_is_used(tmp_path):
    key = "k" * 40
    assert create_app(_config(tmp_path, key)).config["SECRET_KEY"] == key


def test_missing_secret_key_is_generated_once(tmp_path, monkeypatch):
    monkeypatch.setattr(app_module, "BASE_DIR", tmp_path)
    first = create_app(_config(tmp_path, "")).config["SECRET_KEY"]
    second = create_app(_config(tmp_path, "")).config["SECRET_KEY"]
    assert len(first) == 64 and first == second
    key_file = tmp_path / "instance" / "secret_key"
    assert key_file.read_text() == first
    assert key_file.stat().st_mode & 0o777 == 0o600
