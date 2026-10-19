---
status: accepted
date: 2026-10-17
---

# Telegram is the external messaging channel, hardened around its weak webhook verification

Both briefs require at least one agent to be reachable over WhatsApp, Telegram or Slack, and the Yuno brief also requires verified inbound webhooks. We chose **Telegram**. Setup takes about two minutes (one BotFather token) and the bot works on phone and desktop. Slack needs a full app and workspace install. WhatsApp needs Meta Business onboarding and limits replies to a 24-hour window. The price is that Telegram has the weakest of the three verification schemes: a **shared secret** (`secret_token`), which Telegram sends back in the `X-Telegram-Bot-Api-Secret-Token` header. Nothing is signed and there is no timestamp, so a captured request can be replayed. Slack and WhatsApp both HMAC-sign each request. The controls below close most of that gap now, and the upgrade path says what changes for production.

## Considered options

| Channel | Inbound verification | Setup cost | Why not chosen |
|---|---|---|---|
| **Telegram** | Shared secret in a header | ~2 min | Chosen |
| Slack (Events API) | HMAC-SHA256 over `v0:{timestamp}:{body}`, 5-minute replay window | ~30 min, needs a workspace we control | Stronger, but the extra setup was not worth it for a local demo |
| WhatsApp (Cloud API) | HMAC-SHA256 (`X-Hub-Signature-256`) plus a verify-token handshake | Hours: business account, test number, 24-hour window | Onboarding too heavy for a local demo |

## How we manage the risk

| # | Threat | Control in this build | Residual risk |
|---|---|---|---|
| T1 | **Forged webhook**: someone POSTs fake updates to our endpoint | Every request must carry the registered secret, compared in constant time. A missing or wrong secret gets a 401 before anything is parsed, saved or sent to a model. | Anyone holding the secret can still forge requests. It is a bearer secret, not a signature. |
| T2 | **Unauthorised sender**: Telegram bots are public, so anyone who finds the bot can message it. The secret proves the request came *from Telegram*, not that the *person* is allowed. | **Chat-ID allowlist.** Unknown chats get a fixed refusal that never reaches the model, and each chat is rate-limited. | An allowlisted chat that gets compromised (stolen phone, shared group) is trusted. |
| T3 | **Prompt injection through the channel**: inbound text tries to steer an agent that holds tools | Inbound text is handled as untrusted content, the same as tool results. A Side-effecting Tool always waits for approval **in the web UI**, never in the chat, so a chat message cannot approve its own action. Workflows start from chat only on the human command `/triage`, which code parses. The chat Agent's `ChatReply` has no field that starts anything, because a model-set flag could be triggered by injected text. The chat is *notified* when its Run needs approval, and the notice says approval happens only in the web UI. | The agent may still produce misleading *text* replies, but it cannot cause effects without a human approving. |
| T4 | **Replay and duplicate delivery**: Telegram resends whenever it doesn't get a 2xx back, and a captured request can be replayed | `update_id` is unique and recorded. A repeat is acknowledged and ignored. The worker that claims an update writes its Run onto the inbox row in the same transaction (unique `run_id`), so one update produces at most one Run and at most one reply, even with several workers. | None for duplicates. A replayed request carrying a *new* `update_id` is a forgery and is covered by T1. |
| T5 | **Lost messages**: we reply 200 and then crash before processing | The inbound update is **written to the database before** the 200 goes back, and processed from there. A restart picks up anything unprocessed. Replies are stored first and then sent from an outbox with retries, so a failed send is retried rather than lost. | If the process dies before the write, Telegram never got its 200 and resends the update. |
| T6 | **Bot token leakage**: the token *is* the bot's identity, and Telegram puts it in the API URL path (`/bot<token>/sendMessage`), so plain HTTP-client request logging leaks it | The token lives only in `.env` (`.env.example` carries the name only). HTTP-client request logging is turned off, and log and trace redaction masks the `/bot<token>/` pattern. A test fails if the token appears in any log, trace or fixture. | If it leaks anyway: revoke it in BotFather, then re-register the webhook with a new secret. |
| T7 | **Data exposure to a third party**: bot chats are not end-to-end encrypted, so Telegram sees the content | Replies contain conclusions and aggregate figures only. Outbound text goes through the same redaction as logs, so no raw card data, credentials or merchant secrets are sent. | Anything an allowlisted user types is visible to Telegram. |
| T8 | **Flooding the endpoint** | Bad-secret and unknown-chat requests are rejected before any database write or model call, so an attack costs only CPU. Allowlisted chats are rate-limited. | Volumetric attacks on the tunnel are out of scope locally. |
| T9 | **Tunnel exposure**: a cloudflared quick tunnel puts a public HTTPS URL on a laptop | The tunnel points only at a separate `channel-ingress` service, whose single job is to verify a request, write it to the inbox and return 200. The API and UI listen only on `127.0.0.1`, so the network layout itself keeps them off the internet. Ingress connects to Postgres as `yuno_ingress`, which can only write the inbox, the rate counters and the rate-limit event. The URL is random and changes on every start, and `make tunnel` re-registers the webhook each time. | Quick tunnels are meant for testing and have no SLA. They are acceptable for a demo, not for production. |

**Verifying without Telegram.** No cloud access is needed to check any of this. The test and eval suites POST local fixture webhooks for each case: valid secret, bad secret, missing secret, duplicate `update_id`, a chat not on the allowlist, an injection payload, and a payload containing a token. The UI's channel simulator sends through the same handler.

## Upgrade path

Ordered by risk removed per unit of effort:

1. **Restrict where requests can come from.** Accept the webhook only from Telegram's published source ranges (`149.154.160.0/20`, `91.108.4.0/22`) at the ingress layer, so a stolen secret alone is no longer enough (closes most of T1).
2. **Stable, managed ingress.** Replace the quick tunnel with a fixed domain behind a load balancer and WAF (for example ALB + AWS WAF), with TLS terminated there (closes T9).
3. **Managed secrets with rotation.** Move the bot token and webhook secret to a secrets manager. Rotate the secret on a schedule by calling `setWebhook` with the new value (shortens T1/T6 exposure).
4. **Account linking instead of a static allowlist.** A platform user proves they own a Telegram chat with a one-time code, and permissions then follow the *platform user* rather than the chat ID (closes T2's compromised-chat case and supports many users).
5. **Durable inbound queue.** Replace the database inbox with a queue (for example SQS) with a dead-letter queue, so processing scales and failures can be inspected (hardens T5).
6. **Add a signed channel.** Slack's Events API (HMAC with a 5-minute replay window), or WhatsApp's `X-Hub-Signature-256` for customer-facing use. Every channel adapter verifies, parses and sends behind one interface, so adding a channel changes no agent or orchestration code. For high-assurance flows, prefer a signed channel over Telegram (closes the root cause of T1).
7. **Approvals in the channel, only on a signed channel.** For example Slack interactive buttons. Each one must carry a verified approver identity and be checked against the same approval policy as the web UI. Telegram stays notify-only for approvals.
