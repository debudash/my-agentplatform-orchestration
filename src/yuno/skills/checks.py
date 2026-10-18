"""Skill rules: text only (decision A12), and every Tool a Skill mentions must be usable by its Agent."""

import re
from functools import lru_cache

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from yuno.db.models import Skill, SkillVersion
from yuno.domain.models import AgentSpec, SkillSpec
from yuno.orchestrator.validation import Problem
from yuno.tools.registry import ALWAYS_ALLOWED, PLATFORM_TOOLS

_DATA_FENCES = {"json", "yaml"}
_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})\s*([^\s`]*)")
_INLINE_SHELL = re.compile(r"`\s*(\$ |!)")
_SCRIPT_FILE = re.compile(r"[\w./-]*\.(sh|bash|zsh|ps1|bat|cmd|py|rb|pl)\b", re.IGNORECASE)
_SCRIPT_RUN = re.compile(r"(?:\.{0,2}/[\w./-]*|\b(?:python3?|bash|sh|zsh|node|deno|bun|pwsh|powershell|ruby|perl|"
                         r"source|exec)\s+[\w./-]*)\.(js|mjs|cjs|ts)\b", re.IGNORECASE)


# ISS-064: a word-boundary match missed `yuno_propose_routing_change` (the `_` before it is a word character)
# and was case-sensitive, so a Skill could name a Tool its Agent lacks and still save. The convention is now
# that Skills name Tools in backticks; backticked names count with or without the MCP `yuno_` prefix, in any
# case, and so do bare names containing an underscore. One-word names (`remember`) count only in backticks,
# so prose like "remember to cite" isn't a mention.
@lru_cache
def _tool_patterns(tools: tuple[str, ...]) -> tuple[re.Pattern[str], re.Pattern[str]]:
    names = "|".join(re.escape(t) for t in sorted(tools, key=len, reverse=True))
    bare = "|".join(re.escape(t) for t in sorted(tools, key=len, reverse=True) if "_" in t) or r"(?!)"
    backticked = re.compile(rf"`\s*(?:yuno_)?({names})\s*`", re.IGNORECASE)
    plain = re.compile(rf"(?<![A-Za-z0-9])(?:yuno_)?({bare})(?![A-Za-z0-9_])", re.IGNORECASE)
    return backticked, plain


def mentioned_tools(body: str, tools: tuple[str, ...] = PLATFORM_TOOLS) -> list[str]:
    backticked, plain = _tool_patterns(tuple(tools))
    return sorted({m.lower() for m in backticked.findall(body) + plain.findall(body)})


# ISS-065: only shell-tagged fences were refused, so an unlabelled or ```text block, a ```` fence, an indented
# code block or a `$ curl …` line carried commands into a Skill, and the description wasn't checked at all.
# Decision A12 is now an allow-list: code may appear only in ```json / ```yaml blocks, in body and description.
def text_problems(text: str, element: str = "skill:body") -> list[Problem]:
    problems: list[Problem] = []

    def refuse(message: str) -> None:
        problems.append(Problem(element, f"Skills are text only: {message}"))

    fence: tuple[str, int] | None = None  # (marker char, length) while inside a data block
    after_blank = True
    for n, line in enumerate(text.splitlines(), 1):
        opener = _FENCE.match(line)
        if fence:
            if opener and opener.group(1)[0] == fence[0] and len(opener.group(1)) >= fence[1] and not opener.group(2):
                fence = None
            after_blank = False
            continue
        stripped = line.strip()
        if opener:
            marker, info = opener.group(1), opener.group(2).lower()
            if len(marker) > 3:
                refuse(f"line {n}: use a three-character fence (only json or yaml blocks are allowed)")
            elif info not in _DATA_FENCES:
                refuse(f"line {n}: only json or yaml code blocks are allowed, not {info or 'an unlabelled block'}")
            fence = (marker[0], len(marker))
        elif stripped.startswith(("!", "$ ")) or _INLINE_SHELL.search(line):
            refuse(f"line {n}: remove the shell command {stripped[:40]!r}")
        elif after_blank and stripped and line.startswith(("    ", "\t")):
            refuse(f"line {n}: indented code blocks are not allowed")
        after_blank = not stripped
    if script := _SCRIPT_FILE.search(text) or _SCRIPT_RUN.search(text):
        refuse(f"remove the script reference {script.group(0)!r}")
    return problems


def spec_problems(spec: SkillSpec) -> list[Problem]:
    return text_problems(spec.body, "skill:body") + text_problems(spec.description, "skill:description")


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
        .where(Skill.name.in_(names), Skill.deleted.is_(False),
               SkillVersion.version == Skill.current_version))).all()
    return {name: list(tools) for name, tools in rows}


async def agent_skill_problems(session: AsyncSession, agent: AgentSpec) -> list[Problem]:
    return attachment_problems(agent, await current_tools(session, agent.skills))
