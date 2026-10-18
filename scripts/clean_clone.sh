#!/usr/bin/env bash
# Clean-clone check: a fresh clone with no secrets must pass `make test` and `make eval`.
# Runs in a temp directory under its own compose project names, so it never touches your stack or .env.
set -euo pipefail
repo_root="$(git rev-parse --show-toplevel)"
work="$(mktemp -d)"
# ISS-063: its own compose project and image tag, so it never reuses or replaces another checkout's images.
export YUNO_TEST_PROJECT="yuno-clean-$(basename "$work" | tr '[:upper:]' '[:lower:]' | tr -cd 'a-z0-9')"
export YUNO_IMAGE_TAG="$YUNO_TEST_PROJECT"
trap 'rm -rf "$work"' EXIT
git clone --quiet "$repo_root" "$work/clone"
cd "$work/clone"
[ -f .env ] && { echo "clean clone unexpectedly contains .env"; exit 1; }
echo "== clean clone at $(git rev-parse --short HEAD) =="
make test
if ls evals/cassettes/*/*.json >/dev/null 2>&1; then
  make eval
else
  echo "no cassettes committed yet; skipping make eval"
fi
echo "== clean-clone check passed =="
