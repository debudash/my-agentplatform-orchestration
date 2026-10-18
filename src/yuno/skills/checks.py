"""Skill rules: text only (decision A12), and every Tool a Skill mentions must be usable by its Agent."""

import re

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from yuno.db.models import Skill, SkillVersion
from yuno.domain.models import AgentSpec
from yuno.orchestrator.validation import Problem
from yuno.tools.registry import ALWAYS_ALLOWED, PLATFORM_TOOLS

_TOOL_PATTERN = re.compile(r"(?<![\w])(" + "|".join(sorted(PLATFORM_TOOLS, key=len, reverse=True)) + r")(?![\w])")
_SCRIPT_FENCE = re.compile(
    r"^\s*(```|~~~)\s*(bash|sh|shell|zsh|fish|console|shell-session|powershell|pwsh|ps1|bat|cmd|python|py|"
    r"javascript|js|node|ts|typescript|ruby|perl)\b", re.IGNORECASE | re.MULTILINE)
_SCRIPT_FILE = re.compile(r"[\w./-]+\.(sh|bash|zsh|py|js|mjs|ts|ps1|bat|cmd|rb|pl)\b", re.IGNORECASE)


def mentioned_tools(body: str) -> list[str]:
    return sorted(set(_TOOL_PATTERN.findall(body)))


def text_problems(body: str) -> list[Problem]:
    problems = []
    if fence := _SCRIPT_FENCE.search(body):
        problems.append(Problem("skill", f"Skills are text only: remove the {fence.group(2)} code block"))
    if script := _SCRIPT_FILE.search(body):
        problems.append(Problem("skill", f"Skills are text only: remove the script reference {script.group(0)!r}"))
    return problems


def attachment_problems(agent: AgentSpec, tools_by_skill: dict[str, list[str]]) -> list[Problem]:
    """`tools_by_skill` holds the current version's mentioned Tools for every Skill that exists."""
    usable = set(agent.tools) - set(agent.denied_tools)
    problems = []
    for name in agent.skills:
        if name not in tools_by_skill:
            problems.append(Problem(f"skill:{name}", f"unknown Skill {name!r}"))
            continue
        for tool in tools_by_skill[name]:
            if tool in ALWAYS_ALLOWED and tool not in agent.denied_tools:
                continue
            if tool not in usable:
                why = "denies" if tool in agent.denied_tools else "does not have"
                problems.append(Problem(f"skill:{name}", f"Skill {name!r} mentions Tool {tool!r}, which Agent "
                                                         f"{agent.name!r} {why}"))
    return problems


async def current_tools(session: AsyncSession, names: list[str]) -> dict[str, list[str]]:
    if not names:
        return {}
    rows = (await session.execute(
        select(Skill.name, SkillVersion.tools_mentioned).join(SkillVersion, SkillVersion.skill_id == Skill.id)
        .where(Skill.name.in_(names), SkillVersion.version == Skill.current_version))).all()
    return {name: list(tools) for name, tools in rows}


async def agent_skill_problems(session: AsyncSession, agent: AgentSpec) -> list[Problem]:
    return attachment_problems(agent, await current_tools(session, agent.skills))
