#!/usr/bin/env bash
# Starts a cloudflared quick tunnel to the ingress service and registers the Telegram webhook.
# Only ingress is reachable through the tunnel (ADR 0001, T9). Needs TELEGRAM_BOT_TOKEN in .env.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
set -a; source .env; set +a
: "${TELEGRAM_BOT_TOKEN:?set TELEGRAM_BOT_TOKEN in .env}"
port="${INGRESS_PORT:-8500}"
log="$(mktemp)"
cloudflared tunnel --no-autoupdate --url "http://127.0.0.1:${port}" >"$log" 2>&1 &
pid=$!
trap 'kill $pid 2>/dev/null || true' EXIT
for _ in $(seq 1 60); do
  url="$(grep -oE 'https://[a-z0-9-]+\.trycloudflare\.com' "$log" | head -1 || true)"
  [ -n "$url" ] && break
  sleep 1
done
[ -n "${url:-}" ] || { echo "tunnel did not start"; cat "$log"; exit 1; }
echo "tunnel: $url"
docker compose exec -T worker yuno-register-webhook "$url/telegram/webhook" 2>/dev/null \
  || docker compose run --rm --no-deps --entrypoint python worker -m yuno.channels.register "$url/telegram/webhook"
echo "Telegram webhook registered. Press Ctrl+C to stop the tunnel."
wait $pid
