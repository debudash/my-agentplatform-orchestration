# Runbook

Operating procedures for the platform. Each entry follows the same pattern: **symptom → check → action**. Slices add entries as they are built.

## Start, stop, reset
- **Start:** `make run`. It's ready when `make smoke` passes.
- **Stop:** `make down`. Data is kept in the `pgdata` volume.
- **Reset all data:** `make reset`. This drops the volumes, then migrates and seeds again. **It is destructive.**
- **Logs for one service:** `docker compose logs -f <service>`. They're JSON, so filter by `run_id` with `| grep <run_id>`.

## Health
- **Symptom:** the UI shows "API unreachable". **Check:** `curl 127.0.0.1:${API_PORT:-8000}/readyz`. **Action:** check which dependency `readyz` reports as down, then `docker compose ps` and restart that service.

_Entries for stuck Runs, approval backlogs, an exhausted budget, rotating the Telegram token, cassette misses and the watchdog are added by the slices that build those features._
