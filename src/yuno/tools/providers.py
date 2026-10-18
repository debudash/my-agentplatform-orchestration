"""Provider status from the provider-sandbox service. Incident titles and notes are outside text, so untrusted."""

import httpx
from pydantic import ValidationError

from yuno.domain.models import ProviderStatus, ToolErrorCode, ToolResult
from yuno.observability.tracing import headers_for
from yuno.settings import get_settings
from yuno.tools.context import error
from yuno.tools.evidence import evidence_id
from yuno.tools.untrusted import wrap


def status_result(status: ProviderStatus) -> ToolResult:
    """Status data with an evidence_id; each incident's title and note go to `untrusted_text` only."""
    data = {"provider": status.provider, "status": status.status,
            "incidents": [{"index": n, "started_at": i.started_at} for n, i in enumerate(status.incidents)]}
    untrusted = [wrap(f"provider:{status.provider}:incident:{n}:{part}", text)
                 for n, i in enumerate(status.incidents)
                 for part, text in (("title", i.title), ("note", i.note)) if text]
    return ToolResult(ok=True, data=data, evidence_id=evidence_id("p", status.model_dump(mode="json")),
                      untrusted_text=untrusted)


async def get_provider_status(provider: str, http_seconds: float) -> ToolResult:
    url = f"{get_settings().provider_sandbox_url}/providers/{provider}/status"
    try:
        async with httpx.AsyncClient(timeout=http_seconds) as client:
            resp = await client.get(url, headers=headers_for(url))
    except httpx.TimeoutException as exc:  # surfaced as transient so the MCP server retries with backoff
        raise TimeoutError(str(exc)) from exc
    except httpx.TransportError as exc:
        raise ConnectionError(str(exc)) from exc
    if resp.status_code == 404:
        return error(ToolErrorCode.NOT_FOUND, f"unknown provider {provider!r}")
    if resp.status_code >= 500:  # transient: the MCP server retries, then returns a retryable UPSTREAM_ERROR
        raise ConnectionError(f"provider status service returned {resp.status_code}")
    resp.raise_for_status()
    try:
        status = ProviderStatus.model_validate_json(resp.content)
    except ValidationError:
        return error(ToolErrorCode.UPSTREAM_ERROR, "provider status service sent a malformed response")
    return status_result(status)
