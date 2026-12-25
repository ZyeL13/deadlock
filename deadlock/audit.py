"""Audit Trail (spike): append-only, hash-chained event log.

Each entry commits to the previous entry's hash, so removing or editing
history breaks the chain and is detectable. Completion and verdicts are
read from this log, not from receipts — the authoritative-log principle
carried over from the Dialectica verifier operation.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone

GENESIS = "0" * 64


class AuditTrail:
    def __init__(self) -> None:
        self.entries: list[dict] = []

    def append(self, event: str, payload: dict, at: str | None = None) -> dict:
        prev_hash = self.entries[-1]["hash"] if self.entries else GENESIS
        entry = {
            "seq": len(self.entries) + 1,
            "at": at or datetime.now(timezone.utc).isoformat(),
            "event": event,
            "payload": payload,
            "prev_hash": prev_hash,
        }
        canonical = json.dumps(entry, sort_keys=True, separators=(",", ":"))
        entry["hash"] = hashlib.sha256(canonical.encode()).hexdigest()
        self.entries.append(entry)
        return entry

    def verify_chain(self) -> bool:
        prev_hash = GENESIS
        for i, entry in enumerate(self.entries, start=1):
            try:
                if entry["prev_hash"] != prev_hash or entry["seq"] != i:
                    return False
                body = {k: entry[k] for k in
                        ("seq", "at", "event", "payload", "prev_hash")}
                canonical = json.dumps(body, sort_keys=True,
                                       separators=(",", ":"))
                if hashlib.sha256(canonical.encode()).hexdigest() \
                        != entry["hash"]:
                    return False
            except (KeyError, TypeError):
                return False  # malformed entry: broken, not a crash
            prev_hash = entry["hash"]
        return True

    def to_jsonl(self) -> str:
        return "\n".join(json.dumps(e, sort_keys=True) for e in self.entries)
