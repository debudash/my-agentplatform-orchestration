"""Live-mode spend per UTC day, in a small JSON file outside the database.

The daily budget is checked against this ledger as well as the model_calls table, so recreating the database
(`make eval-record` runs `down -v` afterwards) never resets what was spent today. One gateway process
writes it; each call reads, adds and rewrites the day's file.
"""

import json
from datetime import UTC, datetime
from pathlib import Path


class SpendLedger:
    def __init__(self, root: str | Path):
        self.root = Path(root)

    def _path(self, day: str) -> Path:
        return self.root / f"spend-{day}.json"

    @staticmethod
    def today() -> str:
        return datetime.now(UTC).date().isoformat()

    def spent(self, day: str | None = None) -> float:
        path = self._path(day or self.today())
        return float(json.loads(path.read_text(encoding="utf-8"))["usd"]) if path.exists() else 0.0

    def add(self, usd: float, day: str | None = None) -> float:
        day = day or self.today()
        total = round(self.spent(day) + usd, 6)
        self.root.mkdir(parents=True, exist_ok=True)
        tmp = self._path(day).with_suffix(".tmp")
        tmp.write_text(json.dumps({"day": day, "usd": total}), encoding="utf-8")
        tmp.replace(self._path(day))
        return total
