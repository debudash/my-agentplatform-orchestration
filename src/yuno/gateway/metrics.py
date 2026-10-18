"""The gateway's Prometheus metrics, counted in process and served at /metrics.

Only what the database doesn't hold. Model calls, tokens and cost have one source, the `model_calls` rows, and
the API serves them (`yuno_model_calls_total`, `yuno_tokens_total`, `yuno_cost_usd_total`).
"""

from prometheus_client import Counter, Histogram

LATENCY = Histogram("yuno_gateway_model_call_seconds", "Model call latency through the gateway", ["mode"],
                    buckets=(0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30, 60, 120, 300))
BUDGET_REFUSALS = Counter("yuno_gateway_budget_refusals", "Calls refused by the daily or per-Run budget", ["scope"])
UPSTREAM_RETRIES = Counter("yuno_gateway_upstream_retries", "Transient Anthropic errors retried with backoff",
                           ["status"])
CASSETTE_MISSES = Counter("yuno_gateway_cassette_misses", "Replay requests with no recording (answered 409)")
BUDGET_SCOPES = ("daily", "run")


def init(mode: str) -> None:
    """Create the common series at zero, so a scrape before the first call already lists them."""
    LATENCY.labels(mode=mode)
    for scope in BUDGET_SCOPES:
        BUDGET_REFUSALS.labels(scope=scope)


def refusal(scope: str) -> None:
    """Count a refusal by the limit that made it; refusals of a malformed request are not budget refusals."""
    if scope in BUDGET_SCOPES:
        BUDGET_REFUSALS.labels(scope=scope).inc()
