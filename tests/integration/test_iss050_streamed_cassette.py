"""ISS-050: replaying a streamed recording to a non-streamed request. Found by: S4 build review."""

from tests.conftest import unique
from tests.integration.test_s4_gateway_modes import LIVE, REPLAY, _body, _post


async def test_iss050_streamed_recording_replays_as_json() -> None:
    """ISS-050: a Cassette recorded from a streamed call answers a non-streamed request with the message.

    Found by: S4 build, reading the replay branch (message was stored only for non-streamed calls).
    """
    marker = unique("iss050")
    live = await _post(LIVE, _body(True, marker))
    assert live.status_code == 200, live.text
    replay = await _post(REPLAY, _body(False, marker))
    assert replay.status_code == 200, replay.text
    message = replay.json()
    assert message["type"] == "message" and message["stop_reason"] == "tool_use"
    assert message["content"][0]["type"] == "tool_use"
    assert message["content"][0]["name"] == "yuno_query_declines"
    assert message["content"][0]["id"] in live.text
    assert message["usage"]["output_tokens"] > 0
