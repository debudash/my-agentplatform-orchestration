"""The agent runtime's neutral interface: callers import from here and never name the adapter behind it."""

from yuno.runtime.opencode import (
    SESSION_HEADER,
    RuntimeSession,
    StepOutcome,
    StepSpec,
    abort_step,
    dispose_idle,
    reap_stale_slots,
    runtime_for,
    session_id_from,
)

__all__ = ["SESSION_HEADER", "RuntimeSession", "StepOutcome", "StepSpec", "abort_step", "dispose_idle",
           "reap_stale_slots", "runtime_for", "session_id_from"]
