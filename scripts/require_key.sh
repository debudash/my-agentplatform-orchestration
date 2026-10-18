#!/usr/bin/env bash
# `make eval-record` guard: refuse to record without a usable ANTHROPIC_API_KEY (from the shell or .env).
# An unset key, an empty one, or one that is only quotes or whitespace (ANTHROPIC_API_KEY="") is refused.
set -euo pipefail
key="${ANTHROPIC_API_KEY:-}"
if [ -z "$key" ] && [ -f .env ]; then
  key="$(grep -E '^ANTHROPIC_API_KEY=' .env | tail -n 1 | cut -d= -f2- || true)"
fi
key="$(printf '%s' "$key" | tr -d "\"' \t\r")"
if [ -z "$key" ]; then
  echo "eval-record needs ANTHROPIC_API_KEY in .env (it is unset or empty)" >&2
  exit 2
fi
