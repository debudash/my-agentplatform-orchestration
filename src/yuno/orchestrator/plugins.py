"""Registers the worker's periodic jobs and Step hooks. Each slice adds its own line here."""

from yuno.channels.processor import deliver_replies, process_inbox, prune_rate_counters
from yuno.executor.runner import execute_approved, expire_pending
from yuno.orchestrator import worker
from yuno.orchestrator.worker import register_tick
from yuno.scheduler.firing import TICK_SECONDS
from yuno.scheduler.firing import tick as scheduler_tick
from yuno.skills.catalog import skills_for

register_tick("scheduler", TICK_SECONDS, scheduler_tick)  # S9
register_tick("inbox", 1.0, process_inbox)  # S5: inbound messages and chat notifications
register_tick("channel_outbox", 1.0, deliver_replies)  # S5
register_tick("rate_counters", 3600.0, prune_rate_counters)  # S5
register_tick("executor", 1.0, execute_approved)  # S2: approved actions, then resume decided Runs
register_tick("approval_expiry", 2.0, expire_pending)  # S2
worker.skills_for = skills_for  # S10: attached Skills, versions pinned per Run
