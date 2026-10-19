"""ISS-136: a Coder's `ls -la` result carried file times, so its next model call never replayed.

Found by: `make eval` after the ISS-133 fix: coder-template-01 replayed its first call and missed the second,
which follows the Coder's `pwd && ls -la && node --version`.
"""

from yuno.gateway.cassettes import cassette_key


def _body(listing: str) -> dict:
    call = {"type": "tool_use", "id": "toolu_a1", "name": "bash", "input": {"command": "pwd && ls -la"}}
    result = {"type": "tool_result", "tool_use_id": "toolu_a1", "content": listing}
    return {"model": "claude-sonnet-5-5", "messages": [{"role": "user", "content": "Write add(a, b) in add.mjs."},
                                                         {"role": "assistant", "content": [call]},
                                                         {"role": "user", "content": [result]}]}


def _listing(when: str, old: str) -> str:
    return (f"total 12\ndrwxr-xr-x 3 node node 4096 {when} .\ndrwxr-xr-x 3 node node 4096 {when} ..\n"
            f"-rw-r--r-- 1 node node  812 {when} opencode.json\n-rw-r--r-- 1 node node   40 {old} README\n")


def test_iss136_file_times_in_a_listing_do_not_change_the_key() -> None:
    recorded = _body(_listing("Oct 19 20:31", "Mar  2  2025"))
    replayed = _body(_listing("Oct 19 21:07", "Mar 14  2024"))
    next_day = _body(_listing("Oct  2 09:05", "Mar  2  2025"))
    assert cassette_key(recorded) == cassette_key(replayed) == cassette_key(next_day)


def test_iss136_listing_contents_still_change_the_key() -> None:
    recorded = _body(_listing("Oct 19 20:31", "Mar  2  2025"))
    other_file = _body(_listing("Oct 19 20:31", "Mar  2  2025").replace("README", "secrets.txt"))
    other_size = _body(_listing("Oct 19 20:31", "Mar  2  2025").replace(" 812 ", " 813 "))
    assert cassette_key(other_file) != cassette_key(recorded)
    assert cassette_key(other_size) != cassette_key(recorded)
