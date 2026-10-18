"""ISS-001: secrets must reach only the services that need them. Found by: S0 spec review."""

from pathlib import Path

import yaml

COMPOSE = yaml.safe_load((Path(__file__).parents[2] / "compose.yaml").read_text(encoding="utf-8"))
SECRET_OWNERS = {"ANTHROPIC_API_KEY": {"gateway", "gateway-sandbox"},  # ISS-123: the sandbox's gateway instance
                 "TELEGRAM_BOT_TOKEN": {"worker", "ingress"},
                 "TELEGRAM_WEBHOOK_SECRET": {"worker", "ingress"}}


def _env_names(service: dict) -> set[str]:
    env = service.get("environment") or {}
    return set(env) if isinstance(env, dict) else {e.split("=", 1)[0] for e in env}


def test_iss001_no_service_loads_the_whole_env_file() -> None:
    for name, service in COMPOSE["services"].items():
        assert "env_file" not in service, f"{name} loads .env wholesale; pass only the variables it needs"


def test_iss001_secrets_reach_only_their_owners() -> None:
    for secret, owners in SECRET_OWNERS.items():
        holders = {name for name, svc in COMPOSE["services"].items() if secret in _env_names(svc)}
        assert holders <= owners, f"{secret} reaches {sorted(holders - owners)}"
