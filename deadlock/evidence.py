"""Evidence Vault (spike): artifacts with integrity metadata.

Every artifact is stored with its SHA-256, size, source, and capture time.
Integrity verification re-hashes the stored bytes: altered evidence is
detected, never silently trusted. This is the component the Dialectica
foundation did not have — built new for DEADLOCK.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import datetime, timezone


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@dataclass
class EvidenceRecord:
    id: str
    type: str
    source: str
    sha256: str
    size_bytes: int
    captured_at: str
    metadata: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "type": self.type,
            "source": self.source,
            "sha256": self.sha256,
            "size_bytes": self.size_bytes,
            "captured_at": self.captured_at,
            "metadata": self.metadata,
        }


class EvidenceVault:
    def __init__(self) -> None:
        self._records: dict[str, EvidenceRecord] = {}
        self._blobs: dict[str, bytes] = {}
        self._counter = 0

    def add(self, type: str, data: bytes, source: str, metadata: dict | None = None,
            captured_at: str | None = None) -> EvidenceRecord:
        self._counter += 1
        record = EvidenceRecord(
            id=f"EV-{self._counter:04d}",
            type=type,
            source=source,
            sha256=sha256_hex(data),
            size_bytes=len(data),
            captured_at=captured_at or datetime.now(timezone.utc).isoformat(),
            metadata=metadata or {},
        )
        self._records[record.id] = record
        self._blobs[record.id] = data
        return record

    def get(self, evidence_id: str) -> EvidenceRecord | None:
        return self._records.get(evidence_id)

    def blob(self, evidence_id: str) -> bytes | None:
        return self._blobs.get(evidence_id)

    def by_type(self, type: str) -> list[EvidenceRecord]:
        return [r for r in self._records.values() if r.type == type]

    def all_records(self) -> list[EvidenceRecord]:
        return list(self._records.values())

    def verify_integrity(self, evidence_id: str) -> bool:
        record = self._records.get(evidence_id)
        blob = self._blobs.get(evidence_id)
        if record is None or blob is None:
            return False
        return sha256_hex(blob) == record.sha256 and len(blob) == record.size_bytes

    def tamper_for_test(self, evidence_id: str, new_data: bytes) -> None:
        """Test hook: simulate altered evidence after capture."""
        self._blobs[evidence_id] = new_data
