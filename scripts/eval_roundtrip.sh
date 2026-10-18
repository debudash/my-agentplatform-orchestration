#!/usr/bin/env bash
# S13-AC3 mechanism, without a key: record eval cases "live" through the gateway against anthropic-stub (a
# fake Anthropic), restart the same gateway in replay mode, replay the cases offline through the runner, and
# require the replay to reproduce the recording exactly (python -m evals.compare --reproduce).
#
# Everything stays in its own compose project: the stub Cassettes, the spend ledger and the two reports go to the
# project's scratch volume, never evals/cassettes, data/spend or evals/reports.
set -euo pipefail
export YUNO_TEST_PROJECT="${YUNO_TEST_PROJECT:-yuno-roundtrip}"
export YUNO_IMAGE_TAG="${YUNO_IMAGE_TAG:-$YUNO_TEST_PROJECT}"
export YUNO_DB=platform_test
export ANTHROPIC_API_KEY=sk-ant-test-0000000000          # fake: the stub only checks that a key is sent
export ANTHROPIC_BASE_URL=http://anthropic-stub:8700
export CASSETTE_DIR=/workspace/roundtrip-cassettes
export SPEND_LEDGER_DIR=/workspace/roundtrip-spend
export MSYS_NO_PATHCONV=1 MSYS2_ENV_CONV_EXCL="CASSETTE_DIR;SPEND_LEDGER_DIR"  # Git Bash: keep container paths
cases="${CASES:-noise-01,provider-spike-01}"
out=/workspace/roundtrip-reports
compose=(docker compose -p "$YUNO_TEST_PROJECT" -f compose.yaml -f compose.test.yaml)
runner() {
  "${compose[@]}" run --rm --entrypoint python test -m evals.runner --split all --cases "$cases" --out "$out" "$@"
}
trap '"${compose[@]}" down -v >/dev/null 2>&1' EXIT

echo "== record through anthropic-stub (gateway live) =="
GATEWAY_MODE=live "${compose[@]}" up -d --build --wait
GATEWAY_MODE=live runner --mode live --label roundtrip-live

echo "== replay the same Cassettes offline (gateway replay) =="
GATEWAY_MODE=replay "${compose[@]}" up -d --no-deps --wait gateway
GATEWAY_MODE=replay runner --mode replay --label roundtrip-replay

GATEWAY_MODE=replay "${compose[@]}" run --rm --no-deps --entrypoint python test -m evals.compare \
  --reproduce "$out/roundtrip-live.json" "$out/roundtrip-replay.json"
echo "== round trip reproduced: the replay scored exactly like the recording =="
