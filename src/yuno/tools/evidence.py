"""Evidence IDs: the content-hash IDs tool results carry, and the citations Handoffs make to them."""

import hashlib
import json
import re
from typing import Any

# q- query_declines, c- compute_stats, p- get_provider_status, a- read_artifact (S11)
MENTION = re.compile(r"\b[qcpa]-[0-9a-f]{8}\b")


def evidence_id(prefix: str, payload: Any) -> str:
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()
    return f"{prefix}-{digest[:8]}"


def mentioned(payload: dict[str, Any]) -> list[str]:
    """Evidence IDs written into a Handoff's text fields (summary, rationale, feedback...), in order."""
    found: list[str] = []
    for key, value in payload.items():
        if key != "evidence_ids" and isinstance(value, str):
            found.extend(m for m in MENTION.findall(value) if m not in found)
    return found
