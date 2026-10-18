"""Platform configuration, read from the environment (see .env.example)."""

from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+asyncpg://yuno:yuno@postgres:5432/platform"
    # The query tools connect with a role that can only SELECT from the payments schema.
    readonly_database_url: str = "postgresql+asyncpg://yuno_readonly:yuno_readonly@postgres:5432/platform"

    # Service locations inside the compose network.
    api_url: str = "http://api:8000"
    gateway_url: str = "http://gateway:8200"
    # ISS-123: the sandbox talks to its own gateway instance, which only accepts calls of running sandboxed Steps.
    sandbox_gateway_url: str = "http://gateway-sandbox:8200"
    gateway_sandbox_only: bool = False
    tools_url: str = "http://tools:8100"
    opencode_url: str = "http://opencode:4096"
    opencode_sandbox_url: str = "http://opencode-sandbox:4096"
    # The sandbox's own MCP server (S11, A26): the only platform tools a sandboxed Agent reaches.
    sandbox_tools_url: str = "http://sandbox-tools:8110"
    routing_url: str = "http://routing:8300"
    provider_sandbox_url: str = "http://provider-sandbox:8400"
    otel_exporter_otlp_endpoint: str = ""
    jaeger_ui_url: str = ""  # set by `make run-obs`; the UI links each Run to its trace there

    # Model gateway. "auto" means live when a key is set, otherwise replay.
    gateway_mode: Literal["auto", "live", "replay", "scripted"] = "auto"
    anthropic_api_key: SecretStr = SecretStr("")
    anthropic_base_url: str = "https://api.anthropic.com"
    cassette_dir: str = "evals/cassettes"
    fallback_model: str = "claude-sonnet-5-5"
    default_agent_model: str = "claude-haiku-5-5"
    judge_model: str = "claude-opus-5-5"

    # Telegram.
    telegram_bot_token: SecretStr = SecretStr("")
    telegram_webhook_secret: SecretStr = SecretStr("")
    telegram_allowed_chat_ids: str = ""
    telegram_api_base: str = "https://api.telegram.org"
    public_webhook_url: str = ""
    # Channels. channel_agent names the Agent that answers chats; empty means the most recently saved
    # Agent with "telegram" in its channels.
    channel_agent: str = ""
    channel_rate_per_minute: int = Field(default=10, ge=1)

    # Memory retention (S8). Conversation Memory: a time window and a maximum number of exchanges.
    # Agent Memory never expires unless a fact has its own expires_at. Run Memory lives as long as its Run;
    # chat history itself is never deleted (ISS-041).
    conversation_retention_hours: float = Field(default=168.0, gt=0)
    conversation_max_exchanges: int = Field(default=10, ge=0, le=50)

    # Platform-wide hard ceilings. The UI cannot raise limits above these.
    ceiling_max_steps: int = Field(default=30, ge=1)
    ceiling_max_wall_seconds: int = Field(default=1800, ge=1)
    ceiling_max_cost_usd: float = Field(default=5.0, gt=0)
    ceiling_max_tokens: int = Field(default=2_000_000, ge=1)
    ceiling_max_tool_calls_per_step: int = Field(default=40, ge=1)
    ceiling_step_timeout_seconds: int = Field(default=300, ge=1)
    daily_budget_usd: float = Field(default=10.0, gt=0)
    # First backoff delay for transient model errors (doubles each retry; a retry-after header wins).
    gateway_retry_base_seconds: float = Field(default=1.0, ge=0)

    # Worker behaviour.
    worker_poll_seconds: float = 0.5
    worker_concurrency: int = Field(default=4, ge=1)
    lease_seconds: int = 30
    # Runtime slots (warm OpenCode workspaces, ISS-070): an idle slot's instance is disposed after this long.
    runtime_slot_idle_seconds: int = Field(default=300, ge=10)
    runtime_slots_kept_idle: int = Field(default=8, ge=0)  # at most this many idle instances stay warm
    approval_ttl_hours: float = 24.0
    # How long a non-autonomous tool call waits for a decision (A24); capped at the Step timeout minus 20 s.
    interaction_approval_wait_seconds: float = Field(default=300.0, gt=0)

    # Routing Change guardrails, checked before a Proposed Action is created (S2-AC7).
    max_route_shift_pct: float = Field(default=50.0, gt=0, le=100)
    blocked_providers: str = "PRV_X"
    max_merchants_per_run: int = Field(default=5, ge=1)
    # Executor: attempts per Proposed Action before it is failed, and how long a claim lasts.
    executor_max_attempts: int = Field(default=5, ge=1)
    executor_lease_seconds: int = Field(default=60, ge=5)
    # Where the executor writes approved sandbox artifacts (release_artifact): <released_dir>/<run id>/<name>.
    released_dir: str = "data/released"

    @property
    def blocked_provider_set(self) -> set[str]:
        return {p.strip() for p in self.blocked_providers.split(",") if p.strip()}

    # Evals. The seeded transactions end at frozen_clock, which is the tools' data clock. Cassette keys don't
    # need seeded IDs: Run, Step and Session IDs, tool-use IDs, timestamps and dates are scrubbed from them.
    # Test only: in scripted gateway mode, record each Step's prompt as a scripted_prompt event (S8).
    test_capture_prompts: bool = False
    # Test only: the worker raises once in a Step's supervise loop when the Run input asks for it (ISS-082).
    test_fault_injection: bool = False
    frozen_clock: str = "2026-10-15T14:30:00+00:00"
    eval_approver: str = "ben"  # the approver who rejects every Proposed Action an eval Run makes
    # Live-mode spend per UTC day, kept outside the database so `down -v` can't reset the daily budget.
    spend_ledger_dir: str = "data/spend"

    @property
    def allowed_chat_ids(self) -> set[int]:
        return {int(x) for x in self.telegram_allowed_chat_ids.replace(" ", "").split(",") if x}

    @property
    def effective_gateway_mode(self) -> str:
        if self.gateway_mode != "auto":
            return self.gateway_mode
        return "live" if self.has_api_key else "replay"

    @property
    def has_api_key(self) -> bool:
        """A key that is set and not just whitespace or quotes (`ANTHROPIC_API_KEY=""` in .env is no key)."""
        return bool(self.anthropic_api_key.get_secret_value().strip().strip("\"'").strip())


@lru_cache
def get_settings() -> Settings:
    return Settings()
