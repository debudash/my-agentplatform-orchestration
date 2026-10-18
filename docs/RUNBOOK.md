# Runbook

Operating procedures for the platform. Each entry follows the same pattern: **symptom → check → action**. Slices add entries as they are built.

## Start, stop, reset
- **Start:** `make run`. It's ready when `make smoke` passes.
- **Stop:** `make down`. Data is kept in the `pgdata` volume.
- **Reset all data:** `make reset`. This drops the volumes, then migrates and seeds again. **It is destructive.**
- **Logs for one service:** `docker compose logs -f <service>`. They're JSON, so filter by `run_id` with `| grep <run_id>`.

## Health
- **Symptom:** the UI shows "API unreachable". **Check:** `curl 127.0.0.1:${API_PORT:-8700}/readyz`. **Action:** check which dependency `readyz` reports as down, then `docker compose ps` and restart that service.

## Telegram channel
- **Rotate the bot token** (if it leaked, or on a schedule). **Action:** in BotFather, run `/revoke`. Put the new token in `.env` as `TELEGRAM_BOT_TOKEN`, run `docker compose up -d ingress worker`, then `make tunnel` to re-register the webhook. The old token stops working at once.
- **Rotate the webhook secret.** **Action:** generate a secret with `python -c "import secrets; print(secrets.token_urlsafe(32))"` and set it as `TELEGRAM_WEBHOOK_SECRET` in `.env`. Run `docker compose up -d ingress worker`, then `make tunnel`. Until `setWebhook` runs with the new secret, ingress returns 401 and Telegram retries, so nothing is lost if you re-register within a few minutes.
- **Symptom:** messages to the bot get no reply. **Check:** the status row on the Channels page (configured? webhook registered?). Run `docker compose logs ingress | grep webhook`: `bad secret` means ingress and Telegram disagree on the secret. Telegram's `getWebhookInfo` shows `last_error_message`. Call it from your own shell only, because its URL contains the token. **Action:** the quick-tunnel URL changes on every start, so rerun `make tunnel`. On a secret mismatch, see "Rotate the webhook secret".
- **Symptom:** a user gets "This bot is private." **Check:** `docker compose logs ingress | grep "unknown chat"` shows their `chat_key` (`telegram:<id>`). **Action:** if they should have access, add the numeric ID to `TELEGRAM_ALLOWED_CHAT_IDS` and run `docker compose up -d ingress worker`. Unknown chats get the refusal at most once an hour and never reach the model.
- **Symptom:** a message was received but never answered. **Check:** run `SELECT channel, chat_key, processed, error FROM inbox_updates ORDER BY created_at DESC LIMIT 20;` and look up the linked Run (where `runs.trigger->>'ref'` is the inbox id). **Action:** an `error` of `delivery failed` means the reply is stored (it shows on the Channels page) but Telegram rejected the send. Any other error means the row was parked. Unprocessed rows are picked up automatically after a worker restart.

_Entries for stuck Runs, approval backlogs, an exhausted budget, rotating the Telegram token, cassette misses and the watchdog are added by the slices that build those features._
