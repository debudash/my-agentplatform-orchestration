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

_Entries for stuck Runs, approval backlogs, an exhausted budget, rotating the Telegram token, cassette misses and the watchdog are added by the slices that build those features._
