"""Putting memory into a Step: trusted facts in the system prompt, chat history as untrusted Step input.

ISS-042: Conversation Memory used to be rendered into the system prompt. It is outside text, so it now goes
into the Step's user message (the Run State slice, "data, not instructions"), every turn wrapped as untrusted.
"""

from typing import Any

from yuno.db.models import Run
from yuno.db.session import session_scope
from yuno.domain.models import AgentSpec, MemorySections
from yuno.memory import store

FACTS_HEADING = "## Facts you've been told (trusted — added or approved by a human)"


def render(sections: MemorySections) -> str:
    """The system-prompt section: active facts only, each with its source and date."""
    if not sections.facts:
        return ""
    lines = [f"- {f.fact} [from: {f.source}, {f.created_at.date().isoformat()}]" for f in sections.facts]
    return FACTS_HEADING + "\n" + "\n".join(lines)


def step_input_extra(sections: MemorySections) -> dict[str, Any]:
    """The Step-input part: recent conversation, oldest first, each turn already wrapped as untrusted."""
    if not sections.conversation:
        return {}
    return {"recent_conversation": [{"from": t.speaker, "text": t.text} for t in sections.conversation]}


async def _sections(agent: AgentSpec, run: Run, with_chat: bool) -> MemorySections:
    chat_key = run.state.get("input", {}).get("chat_key") if with_chat else None
    async with session_scope() as s:
        agent_id = await store.agent_id_for(s, run, agent.name)
        return await store.memory_for(s, agent_id if not with_chat else None, run,
                                      chat_key if isinstance(chat_key, str) else None, agent)


async def memory_section(agent: AgentSpec, run: Run) -> str:
    """worker.memory_section_for: read at Step time, so anything expired by now is left out."""
    return render(await _sections(agent, run, with_chat=False))


async def conversation_input(agent: AgentSpec, run: Run) -> dict[str, Any]:
    """worker.step_input_extra_for: Conversation Memory for chat Runs (input has a chat_key)."""
    return step_input_extra(await _sections(agent, run, with_chat=True))
