# Deploy

## Local (the supported way to run and review)

**You need:** git, Docker (Desktop or Engine with Compose v2), and make. Python, Node and `uv` are only needed on the host if you want to iterate faster; everything runs in containers.

```bash
git clone <repo> && cd yuno-agentplatform
make run          # creates .env from .env.example if missing, builds, migrates, seeds, starts
# UI:  http://127.0.0.1:8780      API docs: http://127.0.0.1:8700/docs
make test         # unit + integration, in containers
make eval         # offline eval from committed cassettes (today 32 of 34 cases reproduce; see ISSUE_LOG)
make eval-scripted  # offline smoke of the eval runner (no key, no cassettes)
make down         # stop everything
```

**Modes**

| `.env` | What you get |
|---|---|
| No keys (the default) | The gateway is in **replay** mode: Runs answer from the committed cassettes. The Telegram channel is replaced by the **channel simulator** in the UI. |
| `ANTHROPIC_API_KEY` | **Live** model calls through the gateway, recorded as cassettes. |
| `GATEWAY_MODE=replay\|live\|scripted` | Overrides the choice above (`auto`, the default, is live with a key and replay without). `make eval` forces replay, `make eval-record` live, `make test` and `make eval-scripted` scripted, all inside the isolated test project. |
| `TELEGRAM_BOT_TOKEN` + `TELEGRAM_ALLOWED_CHAT_IDS` | `make tunnel` starts cloudflared and registers the webhook. Telegram then works. |

**Connecting Telegram (`make tunnel`)**
1. Create a bot with BotFather and put its token in `.env` as `TELEGRAM_BOT_TOKEN`.
2. Put your numeric chat ID in `TELEGRAM_ALLOWED_CHAT_IDS` (comma-separated). If you don't know your ID, message the bot once: ingress logs the `chat_key` it refused.
3. Set `TELEGRAM_WEBHOOK_SECRET`. If it's empty, `make tunnel` prints a fresh one to paste in and stops.
4. Run `make run` (or `docker compose up -d ingress worker` after editing `.env`), then `make tunnel`. It starts cloudflared against `127.0.0.1:${INGRESS_PORT:-8500}`, which is ingress only, never the API or UI, and registers the webhook with the secret. Keep it running. The URL changes every time, so rerun it after a restart.

In replay mode a Run whose requests were never recorded fails with a `cassette_miss` event naming the request; `make eval-record` (with a key) records the Eval Cases and the demo Runs. See RUNBOOK, "Model gateway and evals".

Without a token, use the simulator on the Channels page. It goes through the same inbox and Agent.

Ports are set in `.env` (`API_PORT`, `WEB_PORT`) and bound to `127.0.0.1`. Postgres is not exposed to the host. The routing service publishes no port either: only the executor reaches it, inside the internal `core` network. Only ingress is reachable through the tunnel; `tests/unit/test_s2_s7_units.py` checks that every published port is bound to `127.0.0.1` and that `scripts/tunnel.sh` targets only the ingress port (S7-AC4).

## Production path (documented, not built)

Each local guarantee maps to a managed control:

| Concern | Local | AWS |
|---|---|---|
| Compute | docker compose | ECS on Fargate, one service per container; worker scaled on queue depth |
| Database | Postgres container | RDS for PostgreSQL (Multi-AZ), least-privilege roles per service |
| Inbound webhook | cloudflared tunnel → `ingress` | ALB + AWS WAF → `ingress` only; Telegram source IP ranges allowlisted at the WAF |
| Identity | Header-based user switcher | ALB OIDC authentication (Cognito / corporate IdP) setting identity headers |
| Secrets | `.env` | Secrets Manager, rotated; only `gateway` holds the model key |
| Sandbox isolation | Separate Docker network with no egress | Separate subnet and security group with egress denied except to the gateway; Fargate micro-VM isolation |
| Inbox and queues | Postgres tables | SQS with a dead-letter queue for the inbox |
| Observability | OTel (OTLP HTTP) → optional Jaeger (`make run-obs`); JSON logs on stdout; `/metrics` on api and gateway; `/healthz`, `/readyz` | Same OTLP export to an ADOT collector sidecar per task → AWS X-Ray (trace ID still stored on the Run, so a Run links to its X-Ray trace); stdout JSON → CloudWatch Logs (awslogs driver), queried with Logs Insights on `run_id`/`trace_id`; ADOT scrapes `/metrics` → Amazon Managed Prometheus, Grafana dashboards; CloudWatch alarms on `yuno_queue_depth`, `yuno_approvals_pending`, tool error rate, live spend vs. budget and budget refusals, terminations; ALB target health on `/readyz`, ECS container health on `/healthz` |
| CI/CD | Pipeline defined but disabled | lint → unit → integration → **eval gate** → build → staging smoke and safety → canary → monitor |

### The sandbox in production (S11)
Locally one long-lived `opencode-sandbox` container serves sandboxed Steps one at a time. In production each guarantee becomes a managed control, and the sandbox becomes one per Step:

| Guarantee | Local | AWS |
|---|---|---|
| Reaches only the gateway and sandbox-tools | `sandbox` network, `internal: true`, four members (`opencode-sandbox`, `gateway-sandbox`, `sandbox-tools`, `worker`) | Its own private subnet with no NAT or internet gateway; a security group whose only egress rules are to the gateway's and sandbox-tools' security groups; VPC endpoints only for ECR and CloudWatch Logs |
| Throwaway workspace | One directory per Step on the `sandbox-workspace` volume, removed after the Step; one Step at a time | One Fargate task per sandboxed Step (Firecracker micro-VM), started by the worker through `ecs:RunTask` and stopped after the Step, with ephemeral storage only, so no state (workspace or OpenCode's own session history) outlives a Step |
| Hardening | Non-root, read-only root, tmpfs homes, no capabilities, `no-new-privileges`, pid/memory/CPU limits | Same task-definition settings (`readonlyRootFilesystem`, `user`, Linux parameters with no added capabilities), CPU/memory limits per task, no task role permissions |
| No secrets | No environment at all | No task role, no Secrets Manager access, nothing in the task definition but the image |
| Narrow write path | `sandbox-tools` with the `yuno_sandbox_tools` database role | The same service on ECS with its own IAM-authenticated RDS user holding the same grants |
| Approved releases only | The executor writes `data/released/<run id>/<name>` + `.sha256` | The executor writes to an S3 bucket only it can write to (bucket policy), with Object Lock, the SHA-256 as the object checksum, and the Approval ID as object metadata; delivery pipelines read from there |
| Model calls metered | `gateway-sandbox` (`GATEWAY_SANDBOX_ONLY=true`) ignores `x-yuno-*` headers and serves a call only when OpenCode's session header names a running sandboxed Step, failing closed with 403 (ISS-123) | A separate gateway task in the sandbox subnet with the same rule; the main gateway has no route from that subnet |

### Why not Railway
We checked Railway for a hosted demo (2026-10-17). Every service could run there **except the code-execution sandbox**:
- every service in an environment can reach every other one, and there are no network policies;
- outbound traffic can't be blocked or allowlisted;
- volumes can't be shared;
- there's no built-in authentication for public domains;
- Railway's own sandbox product is in beta and keeps internet access open.

The sandbox's guarantee ("model-written code can reach only the gateway") can't hold there, so we didn't use it.

## CI pipeline

The pipeline is in [`.gitlab-ci.yml`](../.gitlab-ci.yml) and is **disabled by default**. It runs only when the CI/CD variable `YUNO_CI_ENABLED` is `"true"`. Its stages are: lint, unit, integration, eval gate (offline replay, must meet the targets), build, smoke.
