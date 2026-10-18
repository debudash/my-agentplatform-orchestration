"""ISS-126: Ops "Spend today" showed less than the daily budget counts. Found by: the user, comparing Ops with a Run's cost.

The gateway checks the daily budget against the larger of the database and the spend ledger, and the ledger also
holds live calls made by the test project (eval recordings), whose database is dropped afterwards.
"""

from pathlib import Path

from fastapi.testclient import TestClient

from yuno.api.routes_ops import budget_spend
from yuno.gateway.spend import SpendLedger


def test_iss126_gateway_health_reports_the_ledger_spend(tmp_path: Path, monkeypatch) -> None:
    import yuno.gateway.app as gw

    monkeypatch.setattr(gw.settings, "spend_ledger_dir", str(tmp_path))
    SpendLedger(tmp_path).add(0.0588)
    with TestClient(gw.app) as client:
        assert client.get("/healthz").json()["spend_today_usd"] == 0.0588


def test_iss126_ops_spend_is_what_the_budget_counts() -> None:
    assert budget_spend(0.0127, 0.0588) == 0.0588  # eval recordings: only the ledger has them
    assert budget_spend(0.0127, 0.0) == 0.0127  # a fresh ledger never hides database spend
    assert budget_spend(0.0127, None) == 0.0127  # gateway unreachable: the database figure
