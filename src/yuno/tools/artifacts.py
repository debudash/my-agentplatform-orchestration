"""Sandboxed artifacts (S11, decision A26): staged by a sandboxed Agent, read by reviewers, released only after an
Approval. The content is model-written code. The platform stores, hashes and copies it; it never executes it.
"""

import hashlib
import re
import uuid

from sqlalchemy import select

from yuno.db.models import Artifact, Handoff
from yuno.db.session import session_scope
from yuno.domain.models import ArtifactStatus
from yuno.tools.evidence import evidence_id

MAX_ARTIFACT_BYTES = 64 * 1024
REVIEW_CONTRACT = "ReviewVerdict"
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")  # one file name: no directories, no leading dot
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")  # text only: tab, newline and CR are the allowed controls


def sha256(content: str) -> str:
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def stage_problem(name: str, content: str) -> str | None:
    """Why this file can't be staged, or None."""
    if not NAME.match(name) or ".." in name or name.endswith(".sha256"):  # the release writes <name>.sha256
        return "name must be one file name: letters, digits, '.', '_' or '-', no directories, at most 100 chars"
    size = len(content.encode("utf-8"))
    if not 0 < size <= MAX_ARTIFACT_BYTES:
        return f"content must be 1..{MAX_ARTIFACT_BYTES} bytes of UTF-8 text (got {size})"
    if _CONTROL.search(content):
        return "content must be text: control characters other than tab and newline are refused"
    return None


def artifact_evidence(artifact_id: uuid.UUID, digest: str) -> str:
    """The evidence ID a read of this exact artifact produces; an approving review must cite it."""
    return evidence_id("a", {"artifact_id": str(artifact_id), "sha256": digest})


async def stage(run_id: uuid.UUID, step_id: uuid.UUID, name: str, content: str) -> Artifact:
    """Store a staged artifact. The same file staged twice in one Step returns the first row."""
    digest = sha256(content)
    async with session_scope() as s:
        existing = (await s.execute(select(Artifact).where(
            Artifact.step_id == step_id, Artifact.name == name, Artifact.sha256 == digest))).scalar_one_or_none()
        if existing is not None:
            return existing
        row = Artifact(run_id=run_id, step_id=step_id, name=name, content=content, sha256=digest,
                       size=len(content.encode("utf-8")), status=ArtifactStatus.staged)
        s.add(row)
        await s.flush()
        return row


async def find(run_id: uuid.UUID, artifact_id: uuid.UUID | None = None, name: str | None = None) -> Artifact | None:
    """An artifact of this Run, by ID or else the most recently staged one with this name."""
    query = select(Artifact).where(Artifact.run_id == run_id)
    query = query.where(Artifact.id == artifact_id) if artifact_id else query.where(Artifact.name == name)
    async with session_scope() as s:
        return (await s.execute(query.order_by(Artifact.created_at.desc()).limit(1))).scalar_one_or_none()


async def review_problem(run_id: uuid.UUID, artifact: Artifact) -> str | None:
    """A release needs a review of this exact artifact: the latest ReviewVerdict citing its read must approve.

    Only ReviewVerdict Handoffs count, so no other contract (a Coder's own, say) can carry a `verdict` of its own.
    """
    eid = artifact_evidence(artifact.id, artifact.sha256)
    async with session_scope() as s:
        payloads = (await s.execute(select(Handoff.payload).where(
            Handoff.run_id == run_id, Handoff.contract == REVIEW_CONTRACT).order_by(Handoff.created_at))).scalars().all()
    verdicts = [p.get("verdict") for p in payloads if eid in (p.get("evidence_ids") or [])]
    if not verdicts:
        return (f"artifact {artifact.id} has no review in this Run: a reviewer must read it with read_artifact and "
                f"approve it, citing {eid}")
    if verdicts[-1] != "approve":
        return f"the latest review of artifact {artifact.id} did not approve it"
    return None


async def release_problem(run_id: uuid.UUID, artifact_id: uuid.UUID) -> tuple[Artifact | None, str | None]:
    """The artifact to release and why it may not be, in order: staged in this Run, not yet released, reviewed."""
    artifact = await find(run_id, artifact_id=artifact_id)
    if artifact is None:
        return None, f"artifact {artifact_id} was not staged in this Run"
    if artifact.status != ArtifactStatus.staged:
        return artifact, f"artifact {artifact_id} is already {artifact.status}"
    return artifact, await review_problem(run_id, artifact)
