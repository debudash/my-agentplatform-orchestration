---
status: accepted
date: 2026-10-17
---

# Agents propose side effects; the platform carries them out after human approval

The brief requires that 100% of approval-gated actions are blocked until explicitly approved, and that repeated side-effect requests produce at most one effect. We don't use the runtime's own "ask" permission. Instead:
1. A Side-effecting Tool only records a **Proposed Action**: the exact arguments, a content hash, and an idempotency key derived from the Run, the Step and that hash (`sha256(run_id:step_id:args_hash)`, ISS-034).
2. The Run is saved in `awaiting_approval` and no session is held open.
3. A human with the approver role approves it in the UI. They may not approve a Run they started.
4. The platform's **executor** then calls the target system with the stored arguments and the idempotency key. The model is not involved. The target system enforces the key itself.

## Considered options
- **OpenCode's `ask` permission.** The session has to wait open for minutes or hours, pending approvals are lost if the worker restarts, it's hard to prove that what ran is exactly what was approved, and testing the gate means driving the runtime.

## Consequences
- Every guarantee is a database fact a test can check: no execution without an Approval, at most one effect per key, rejected or expired actions never run.
- Guardrails on arguments run before a Proposed Action exists, so Approvers only see requests within policy.
- The same pattern covers memory: an Agent's proposed long-lived fact stays a Pending Memory until a human approves it.
- Approvals can't be given from a messaging channel until there is a signed channel with verified approver identity.
