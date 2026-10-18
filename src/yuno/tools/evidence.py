"""Evidence IDs: the content-hash IDs tool results carry."""

import hashlib
import json
from typing import Any


def evidence_id(prefix: str, payload: Any) -> str:
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()
    return f"{prefix}-{digest[:8]}"

