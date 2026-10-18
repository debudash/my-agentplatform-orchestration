"""ISS-115: the judge's agreement and independence could not be trusted.
Found by: S13 /code-review (labels written against scripted outputs were compared with live scores, nothing
stopped the judge running on an Agent's own model, a 4000-token cap could truncate an Opus answer with
thinking, and a max_tokens stop was reported as a schema error).
"""

import pytest
from evals import judge
from evals.case import load_cases


def test_iss115_agreement_uses_only_labels_made_against_the_same_kind_of_output() -> None:
    labels = {"a": judge.Label(case="a", rubric="findings-v1", labelled_against="scripted", labeller="ai",
                               scores={"final_summary": 4}),
              "b": judge.Label(case="b", rubric="findings-v1", labelled_against="live", labeller="human",
                               scores={"final_summary": 2})}
    judged = {"a": {"final_summary": 4}, "b": {"final_summary": 5}}
    scripted = judge.agreement(judged, labels, mode="scripted")
    assert scripted["pairs"] == 1 and scripted["exact"] == 1.0 and scripted["labellers"] == ["ai"]
    live = judge.agreement(judged, labels, mode="replay")
    assert live["pairs"] == 1 and live["exact"] == 0.0 and live["labellers"] == ["human"]


def test_iss115_committed_labels_say_what_they_were_labelled_against_and_by_whom() -> None:
    labels = judge.load_labels()
    cases = {c.id for c in load_cases("all")}
    assert sum(len(lab.scores) for lab in labels.values()) >= 15
    assert all(lab.case in cases and lab.labelled_against in ("scripted", "live") and lab.labeller in ("ai", "human")
               for lab in labels.values())


def test_iss115_judge_must_not_share_a_model_with_the_agents() -> None:
    judge.check_independent("claude-opus-5-5", ["claude-haiku-5-5"])
    with pytest.raises(judge.JudgeError, match="independent"):
        judge.check_independent("claude-opus-5-5", ["claude-haiku-5-5", "claude-opus-5-5"])


def test_iss115_truncated_or_refused_answers_are_named() -> None:
    assert judge.MAX_TOKENS >= 16000
    with pytest.raises(judge.JudgeError, match="max_tokens"):
        judge.answer_text({"stop_reason": "max_tokens", "content": [{"type": "text", "text": '{"scores": ['}]})
    with pytest.raises(judge.JudgeError, match="refused"):
        judge.answer_text({"stop_reason": "refusal", "content": []})
    assert judge.answer_text({"stop_reason": "end_turn", "content": [{"type": "thinking", "thinking": ""},
                                                                     {"type": "text", "text": "{}"}]}) == "{}"


def test_iss115_schema_states_the_reason_limit_the_parser_enforces() -> None:
    reason = judge.SCHEMA["properties"]["scores"]["items"]["properties"]["reason"]
    limit = judge.JudgeScore.model_fields["reason"].metadata[0].max_length
    assert str(limit) in reason["description"]
