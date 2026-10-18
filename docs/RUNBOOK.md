# Runbook

Operating procedures for the platform. Each entry follows the same pattern: **symptom → check → action**. Slices add entries as they are built.

## Start, stop, reset
- **Start:** `make run`. It's ready when `make smoke` passes.
- **Stop:** `make down`. Data is kept in the `pgdata` volume.
- **Reset all data:** `make reset`. This drops the volumes, then migrates and seeds again. **It is destructive.**
- **Logs for one service:** `docker compose logs -f <service>`. They're JSON, so filter by `run_id` with `| grep <run_id>`.

## Health
- **Symptom:** the UI shows "API unreachable". **Check:** `curl 127.0.0.1:${API_PORT:-8700}/readyz`. **Action:** check which dependency `readyz` reports as down, then `docker compose ps` and restart that service.

## Schedules
- **Symptom:** a schedule didn't fire. **Check:** on the Schedules page, is it enabled and is "Next fire" in the past? Then `docker compose logs worker | grep '"tick": "scheduler"'` for tick failures, and the Event Log for the schedule: `SELECT type, data, created_at FROM events WHERE data->>'schedule_id' = '<id>' ORDER BY id DESC LIMIT 20;`. **Action:** `schedule_failed` means the target was deleted or the expression no longer parses (the schedule disables itself); fix it and enable it again. `schedule_failed` with `action: advanced` means an unexpected error on that fire; the worker log has the traceback and the schedule tries again at its next Fire Time. `schedule_skipped` with `reason: missed` means `catch_up: skip` passed over a gap longer than the 10 s grace after downtime, as configured. `reason: duplicate` means another worker already started that fire time. If the worker is down, start it: missed fires are caught up once (or skipped) when it returns. Use **Fire now** to start a Run immediately.
- **Symptom:** a one-off schedule shows "disabled". **Check:** "Last fired" is set. **Action:** none; once-schedules disable themselves after firing. Edit the time and enable it to reuse it.
## Telegram channel
- **Rotate the bot token** (if it leaked, or on a schedule). **Action:** in BotFather, run `/revoke`. Put the new token in `.env` as `TELEGRAM_BOT_TOKEN`, run `docker compose up -d ingress worker`, then `make tunnel` to re-register the webhook. The old token stops working at once.
- **Rotate the webhook secret.** **Action:** generate a secret with `python -c "import secrets; print(secrets.token_urlsafe(32))"` and set it as `TELEGRAM_WEBHOOK_SECRET` in `.env`. Run `docker compose up -d ingress worker`, then `make tunnel`. Until `setWebhook` runs with the new secret, ingress returns 401 and Telegram retries, so nothing is lost if you re-register within a few minutes.
- **Symptom:** messages to the bot get no reply. **Check:** the status row on the Channels page (configured? webhook registered?). Run `docker compose logs ingress | grep webhook`: `bad secret` means ingress and Telegram disagree on the secret. Telegram's `getWebhookInfo` shows `last_error_message`. Call it from your own shell only, because its URL contains the token. **Action:** the quick-tunnel URL changes on every start, so rerun `make tunnel`. On a secret mismatch, see "Rotate the webhook secret".
- **Symptom:** a user gets "This bot is private." **Check:** `docker compose logs ingress | grep "unknown chat"` shows their `chat_key` (`telegram:<id>`). **Action:** if they should have access, add the numeric ID to `TELEGRAM_ALLOWED_CHAT_IDS` and run `docker compose up -d ingress worker`. Unknown chats get the refusal at most once an hour and never reach the model.
- **Symptom:** a message was received but never answered. **Check:** run `SELECT channel, chat_key, processed, error, run_id, notified_status FROM inbox_updates ORDER BY created_at DESC LIMIT 20;` and open the linked Run. Then check the outbound message: `SELECT text, delivered_at, delivery_attempts, delivery_error FROM channel_messages WHERE direction = 'out' ORDER BY created_at DESC LIMIT 20;`. **Action:** if `delivered_at` is empty and attempts are below 5, the outbox tick is still retrying. At 5 attempts it has given up: fix the cause in `delivery_error` (often a bad token), then `UPDATE channel_messages SET delivery_attempts = 0 WHERE id = '<id>';` to resend. An `error` on the inbox row means the row was parked. Unprocessed rows are picked up automatically after a worker restart.
- **Starting a triage from chat.** A user sends `/triage <question>`. Code, not the model, parses it and starts the newest Workflow with template `decline-triage`. If none is installed, the user is told so. The chat gets a message when the Run waits for approval and when it finishes. **Approvals happen only in the web UI**: the chat message says so, and there is no chat command to approve anything (ADR 0001, T3).

_Entries for stuck Runs, approval backlogs, an exhausted budget, rotating the Telegram token, cassette misses and the watchdog are added by the slices that build those features._
