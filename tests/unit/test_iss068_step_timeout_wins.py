"""ISS-068: a Step that runs out of time ends as step_timeout, not as a runtime HTTP read timeout."""

import asyncio

import pytest

from yuno.domain.models import AgentSpec
from yuno.runtime.opencode import OpenCodeRuntime, RuntimeSession, StepSpec


class _Stop(Exception):
    pass


class _Recording(OpenCodeRuntime):
    def __init__(self) -> None:
        super().__init__("http://opencode:4096")
        self.timeouts: list[float] = []

    def _client(self, timeout: float = 30.0):  # noqa: ANN202
        self.timeouts.append(timeout)
        raise _Stop


# ISS-068 (found by: S10 ISS-067 test, whose timed-out Step sometimes ended "runtime unavailable: ReadTimeout").
def test_iss068_the_prompt_waits_longer_than_the_step_timeout() -> None:
    runtime = _Recording()
    spec = StepSpec(step_id="s", agent=AgentSpec(name="A"), system_prompt="p", user_message="u", timeout_seconds=20)
    with pytest.raises(_Stop):
        asyncio.run(runtime.prompt(RuntimeSession(session_id="ses", directory="/tmp/s", slot_token="t"), spec, "go"))
    # The worker's supervisor stops the Step at its deadline; the HTTP call must not give up first.
    assert runtime.timeouts[0] >= spec.timeout_seconds + 10
