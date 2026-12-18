"""Keep this publisher's contribution to shared account usage bounded."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PUBLISH_INTERVAL_SECONDS = 300
MONTHLY_CLASS_A_LIMIT = 150_000
BUCKET_LIMIT_BYTES = 250_000_000
_NEW_OBJECT_RESERVE_BYTES = 512


class R2BudgetExceeded(RuntimeError):
    """The snapshot remains local when the publisher has no room to upload."""


class UploadBudget:
    def __init__(self, path: Path, now: datetime | None = None):
        self.path = path
        now = now or datetime.now(timezone.utc)
        self.month = now.astimezone(timezone.utc).strftime("%Y-%m")
        self.slot = int(now.timestamp()) // PUBLISH_INTERVAL_SECONDS
        try:
            state = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            state = {"month": self.month, "attempts": 0, "slot": -1}
        if (
            not isinstance(state, dict)
            or not isinstance(state.get("month"), str)
            or type(state.get("attempts")) is not int
            or state["attempts"] < 0
            or type(state.get("slot")) is not int
        ):
            raise R2BudgetExceeded("R2 usage state is invalid. Snapshot kept locally.")
        if state["month"] > self.month or state["slot"] > self.slot:
            raise R2BudgetExceeded("Local clock is behind the recorded R2 usage.")
        self.attempts = state["attempts"] if state["month"] == self.month else 0
        self.last_slot = state["slot"]

    def start(self) -> bool:
        if self.last_slot == self.slot:
            return False
        self.last_slot = self.slot
        self._save()
        return True

    def reserve(self) -> None:
        if self.attempts >= MONTHLY_CLASS_A_LIMIT:
            raise R2BudgetExceeded("Copycat reached its monthly R2 operation budget.")
        self.attempts += 1
        self._save()

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(
            json.dumps({"month": self.month, "attempts": self.attempts, "slot": self.last_slot}),
            encoding="utf-8",
        )
        temporary.replace(self.path)

    def verify_storage(self, client: Any, bucket: str, uploads: dict[str, int]) -> None:
        sizes: dict[str, int] = {}
        continuation: dict[str, str] = {}
        for _ in range(3):
            self.reserve()
            page = client.list_objects_v2(Bucket=bucket, **continuation)
            for entry in page.get("Contents", []):
                sizes[entry["Key"]] = entry["Size"]
            if not page.get("IsTruncated", False):
                break
            continuation = {"ContinuationToken": page["NextContinuationToken"]}
        else:
            raise R2BudgetExceeded("Copycat's R2 bucket could not be completely inventoried.")

        occupied = sum(sizes.values()) + len(sizes) * _NEW_OBJECT_RESERVE_BYTES
        growth = sum(
            max(0, length - sizes[key]) if key in sizes else length + _NEW_OBJECT_RESERVE_BYTES
            for key, length in uploads.items()
        )
        if occupied + growth > BUCKET_LIMIT_BYTES:
            raise R2BudgetExceeded("Copycat's R2 bucket is above its 250 MB storage budget.")
