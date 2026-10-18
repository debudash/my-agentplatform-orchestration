"""ISS-008: the postgres healthcheck waits for the real server, not the init-time socket-only one."""

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]


def test_iss_008_postgres_healthcheck_waits_for_the_tcp_listener() -> None:
    # ISS-008, found by: S1 builder, `make test` failed with migrate "Connect call failed ... 5432" on a fresh volume.
    compose = yaml.safe_load((ROOT / "compose.yaml").read_text(encoding="utf-8"))
    check = " ".join(compose["services"]["postgres"]["healthcheck"]["test"])
    assert "pg_isready" in check and "-h 127.0.0.1" in check, "the init-time server only listens on a socket"
