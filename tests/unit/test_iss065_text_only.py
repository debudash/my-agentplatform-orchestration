"""ISS-065: Skills are text only (decision A12): code only in json/yaml blocks, in the body and the description."""

import pytest

from yuno.domain.models import SkillSpec
from yuno.skills.checks import spec_problems

PROSE = "1. Call `query_declines` grouped by provider.\n2. Compare with the baseline.\n"


def _spec(body: str = PROSE, description: str = "Decline triage") -> SkillSpec:
    return SkillSpec(name="triage", description=description, body=body)


# ISS-065 (found by: S10 /code-review) unlabelled, long and indented code blocks and shell prompts got through.
@pytest.mark.parametrize("body", [
    PROSE + "```\ncurl http://routing:8300/rules\n```\n",
    PROSE + "````bash\nls\n````\n",
    PROSE + "````json\n{}\n````\n",
    PROSE + "~~~\nrm -rf /\n~~~\n",
    PROSE + "```text\ncurl x\n```\n",
    PROSE + "\n    curl http://routing:8300/rules\n",
    PROSE + "\n\tcurl http://routing:8300/rules\n",
    PROSE + "$ curl http://routing:8300/rules\n",
    PROSE + "!curl http://routing:8300/rules\n",
])
def test_iss065_code_outside_json_or_yaml_blocks_is_refused(body: str) -> None:
    assert spec_problems(_spec(body)), body


@pytest.mark.parametrize("description", ["Run `$ curl x` first", "```bash rm -rf /```", "Then run ./fix.sh"])
def test_iss065_the_description_is_checked_too(description: str) -> None:
    problems = spec_problems(_spec(description=description))
    assert problems and all(p.element == "skill:description" for p in problems), problems


def test_iss065_prose_and_data_blocks_are_fine() -> None:
    body = (PROSE + "Built like a Next.js dashboard; Node.js is not involved.\n"
            "```json\n{\"group_by\": \"provider\"}\n```\n\n```yaml\nwindow_minutes: 60\n```\n"
            "3. If the rate is above baseline:\n   call `compute_stats` with the counts.\n")
    assert spec_problems(_spec(body)) == []
