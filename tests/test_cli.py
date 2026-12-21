from datetime import date, timedelta

import pytest

from app import cli
from app.models import LeaveRequest, User


# A week that contains Christmas Eve (a public holiday three days after the 21st)
# and start days whose fixed offsets land on a weekend.
@pytest.mark.parametrize("offset", range(7))
def test_seed_demo_succeeds_whatever_the_day(app, monkeypatch, offset):
    today = date(2026, 12, 21) + timedelta(days=offset)

    class FrozenDate(date):
        @classmethod
        def today(cls):
            return today

    monkeypatch.setattr(cli, "date", FrozenDate)

    result = app.test_cli_runner().invoke(args=["seed-demo", "--employees", "2"])

    assert result.exit_code == 0, result.output or repr(result.exception)
    assert "Demo data created" in result.output
    assert User.query.count() == 4
    requests = LeaveRequest.query.all()
    assert len(requests) == 2
    assert all(r.working_days >= 1 for r in requests)
