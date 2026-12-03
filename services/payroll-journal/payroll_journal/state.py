"""Local record of what has been posted, so a rerun does not even ask Akaunting.

Akaunting's unique `number` is the real guard; this file only saves round trips
and gives operators a quick view of what went where.
"""

import json
import os
import tempfile
from datetime import UTC, datetime
from pathlib import Path


class PostedLedger:
    def __init__(self, path: Path):
        self._path = path
        self._entries: dict[str, dict] = {}
        if path.exists():
            self._entries = json.loads(path.read_text() or "{}")

    def has(self, number: str) -> bool:
        return number in self._entries

    def record(self, number: str, *, payroll_entry: str, transaction_id: int | None) -> None:
        self._entries[number] = {
            "payroll_entry": payroll_entry,
            "transaction_id": transaction_id,
            "posted_at": datetime.now(UTC).isoformat(timespec="seconds"),
        }
        self._flush()

    def numbers_for(self, payroll_entry: str) -> list[str]:
        return sorted(n for n, e in self._entries.items() if e["payroll_entry"] == payroll_entry)

    def _flush(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self._path.parent, prefix=".posted-", suffix=".json")
        with os.fdopen(fd, "w") as handle:
            json.dump(self._entries, handle, indent=2, sort_keys=True)
        os.replace(tmp, self._path)
