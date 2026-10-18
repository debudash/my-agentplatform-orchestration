"""Registers the worker's periodic jobs and Step hooks. Each slice adds its own line here."""

from yuno.orchestrator.worker import register_tick
from yuno.scheduler.firing import TICK_SECONDS
from yuno.scheduler.firing import tick as scheduler_tick

register_tick("scheduler", TICK_SECONDS, scheduler_tick)
