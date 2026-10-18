"""Versioned model price table (USD per million tokens). Checked against Anthropic pricing 2026-10-17."""

from dataclasses import dataclass

PRICE_TABLE_VERSION = "2026-10-17"


@dataclass(frozen=True)
class Price:
    input: float
    output: float
    cache_read: float
    cache_write: float


PRICES: dict[str, Price] = {
    "claude-haiku-5-5": Price(0.10, 0.50, 0.01, 0.125),
    "claude-sonnet-5-5": Price(2.00, 10.00, 0.20, 2.50),
    "claude-opus-5-5": Price(4.00, 20.00, 0.20, 5.00),
    "claude-sonnet-5": Price(2.00, 10.00, 0.20, 2.50),
}
# The models an Agent may choose (decision K7). Other priced models only cost old Runs.
SELECTABLE_MODELS: tuple[str, ...] = ("claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5")
_UNKNOWN = Price(4.00, 20.00, 0.40, 5.00)  # unknown models are costed pessimistically


def cost_usd(model: str, tokens_in: int, tokens_out: int, cache_read: int = 0, cache_write: int = 0) -> float:
    p = PRICES.get(model, _UNKNOWN)
    return (tokens_in * p.input + tokens_out * p.output + cache_read * p.cache_read
            + cache_write * p.cache_write) / 1_000_000


def worst_case_usd(model: str, est_input_tokens: int, max_tokens: int) -> float:
    return cost_usd(model, est_input_tokens, max_tokens)
