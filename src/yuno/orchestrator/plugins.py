"""Registers the worker's periodic jobs and Step hooks. Each slice adds its own line here."""

from yuno.orchestrator.worker import register_tick
from yuno.scheduler.firing import tick as scheduler_tick

register_tick("scheduler", 2.0, scheduler_tick)
