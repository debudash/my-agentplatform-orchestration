"""The gateway's Prometheus metrics, counted in process as calls happen and served at /metrics."""

from prometheus_client import Counter, Histogram

MODEL_CALLS = Counter("yuno_gateway_model_calls", "Model calls answered, by mode, model and outcome",
                      ["mode", "model", "status"])
LATENCY = Histogram("yuno_gateway_model_call_seconds", "Model call latency through the gateway", ["mode"],
                    buckets=(0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30, 60, 120, 300))
COST = Counter("yuno_gateway_cost_usd", "Metered model cost in USD (replayed and scripted calls costed as live)",
               ["mode", "model"])
BUDGET_REFUSALS = Counter("yuno_gateway_budget_refusals", "Calls refused by the daily or per-Run budget", ["scope"])
UPSTREAM_RETRIES = Counter("yuno_gateway_upstream_retries", "Transient Anthropic errors retried with backoff",
                           ["status"])


def init(mode: str, model: str) -> None:
    """Create the common series at zero, so a scrape before the first call already lists them."""
    MODEL_CALLS.labels(mode=mode, model=model, status="ok")
    LATENCY.labels(mode=mode)
    COST.labels(mode=mode, model=model)
    for scope in ("daily", "run"):
        BUDGET_REFUSALS.labels(scope=scope)


def model_call(mode: str, model: str, latency_ms: int, cost_usd: float, error: str | None = None) -> None:
    MODEL_CALLS.labels(mode=mode, model=model, status="error" if error else "ok").inc()
    LATENCY.labels(mode=mode).observe(latency_ms / 1000)
    COST.labels(mode=mode, model=model).inc(cost_usd)


def refusal(message: str) -> None:
    if "yuno_budget_exceeded" in message:
        BUDGET_REFUSALS.labels(scope="daily" if "daily budget" in message else "run").inc()
