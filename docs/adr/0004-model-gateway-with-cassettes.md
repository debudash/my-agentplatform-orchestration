---
status: accepted
date: 2026-10-17
---

# All model traffic goes through our own gateway, which records and replays it

The Yuno brief requires real models in the primary workflow ("no mocked calls") and also a mandatory deterministic local fallback with no cloud dependency for evaluation. We point OpenCode's Anthropic provider at our own **model gateway**, which speaks the Anthropic Messages API, has three modes, and holds the API key:
- **live** passes calls to Anthropic and records Cassettes;
- **replay** answers from Cassettes and fails loudly when a request has no recording;
- **scripted** answers from a script per test.

Evaluations therefore measure real model behaviour and still run offline and identically on any machine. Tools always run for real; only the model is replayed.

## Considered options
- **A hand-scripted fake model for evals.** Deterministic, but it measures the scripts, not the agents.
- **A local model through Ollama at temperature 0.** Not reliably deterministic across hardware, slow, and weak at tool calling.
- **Calling Anthropic directly from OpenCode.** No deterministic fallback, no single point for metering and budgets, and the key would be exposed to every runtime container.

## Consequences
- The gateway is also where budgets are enforced before each call, where tokens and cost are metered, where requests are cleaned for the target model (sampling parameters the model rejects are removed, thinking display is forced to `omitted`), and where a refused call falls back to a second model.
- Cassette keys hash a normalised request: run, step, session and tool-use IDs, timestamps, dates and OpenCode's environment block are removed. An earlier draft added an eval mode with seeded IDs and a frozen clock; it isn't needed, because none of those values reach a key, and the seeded transactions end at a fixed data clock so tool results repeat. `tests/integration/test_s4_key_stability.py` runs one Agent twice through OpenCode and gets the same keys. Pinning the OpenCode version is part of keeping keys stable.
- Changing a prompt invalidates its Cassettes. `make eval-record` re-records them, which needs an API key.
- Cassettes are committed with bodies only (no headers), and a test scans them, the eval reports and the test fixtures for secrets.
- Live spend per UTC day is also kept in a ledger file outside the database (`data/spend/`), so recreating the database never resets the daily budget.
- Scripted runs of the eval runner prove the harness only: their reports carry a banner, they can't be gated, and they are never stored as eval results.
