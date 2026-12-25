"""Stage 1: persistent Contract Engine + Evidence Vault.

On-disk layout per case:
  <root>/cases/<case_id>/
    contract.json            current version
    contract.v<N>.json       prior versions, never overwritten
    evidence/index.json      evidence records (hash, size, source, time)
    evidence/<EV-id>.bin     artifact bytes, re-hashed on verify
    audit.jsonl              append-only hash-chained event log
    dispute.json             claims + objections (Stage 2 builds on this)
    verdict.json             latest verdict, if decided

Principles carried from the spike: contracts are content-hashed,
evidence integrity is re-verified from disk bytes (never trusted from
the index alone), history edits break the audit chain detectably.
"""
from __future__ import annotations

import fcntl
import json
import os
import re
import shutil
import tempfile
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

from .audit import AuditTrail
from .contract import AcceptanceCriterion, Contract
from .evidence import EvidenceRecord, sha256_hex

DEFAULT_ROOT = Path(__file__).resolve().parent.parent / "data"

# Identifiers become filesystem paths; anything outside this alphabet is
# rejected so a hostile case/evidence id cannot traverse out of the store.
_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_FILE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}\.json$")


def validate_id(value: str, kind: str = "id") -> str:
    if not _ID_RE.match(value or "") or ".." in value:
        raise ValueError(f"invalid {kind}: {value!r}")
    return value


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def validate_contract(contract: Contract) -> list[str]:
    errors = []
    if not contract.id.strip():
        errors.append("contract id is empty")
    if not contract.title.strip():
        errors.append("contract title is empty")
    if not contract.executor.strip() or not contract.challenger.strip():
        errors.append("executor and challenger are required")
    if contract.executor == contract.challenger:
        errors.append("executor and challenger must differ (independence)")
    if not contract.criteria:
        errors.append("at least one acceptance criterion is required")
    seen = set()
    for c in contract.criteria:
        if c.id in seen:
            errors.append(f"duplicate criterion id {c.id}")
        seen.add(c.id)
        if not c.description.strip():
            errors.append(f"criterion {c.id} has empty description")
        if not c.required_evidence:
            errors.append(f"criterion {c.id} requires no evidence")
    return errors


def contract_from_dict(d: dict) -> Contract:
    return Contract(
        id=d["id"], title=d["title"], scope=d["scope"],
        executor=d["executor"], challenger=d["challenger"],
        criteria=[AcceptanceCriterion(**c) for c in d["criteria"]],
        constraints=d.get("constraints", []),
        version=d.get("version", 1),
    )


class CaseStore:
    def __init__(self, root: Path | str = DEFAULT_ROOT):
        self.root = Path(root)
        (self.root / "cases").mkdir(parents=True, exist_ok=True)

    def _locked(self, case_id: str):
        """Per-case advisory file lock: concurrent writers serialize
        instead of racing the evidence index into duplicate IDs.
        Single-host only; not a distributed lock."""
        import contextlib

        @contextlib.contextmanager
        def _ctx():
            d = self.case_dir(case_id)
            d.mkdir(parents=True, exist_ok=True)
            with open(d / ".lock", "a+") as lock_file:
                fcntl.flock(lock_file, fcntl.LOCK_EX)
                try:
                    yield
                finally:
                    fcntl.flock(lock_file, fcntl.LOCK_UN)
        return _ctx()

    def case_dir(self, case_id: str) -> Path:
        return self.root / "cases" / validate_id(case_id, "case id")

    def list_cases(self) -> list[str]:
        return sorted(p.name for p in (self.root / "cases").iterdir()
                      if p.is_dir())

    # --- contracts -----------------------------------------------------
    def create_case(self, contract: Contract, at: str | None = None) -> Path:
        errors = validate_contract(contract)
        if errors:
            raise ValueError("invalid contract: " + "; ".join(errors))
        d = self.case_dir(contract.id)
        if d.exists():
            raise FileExistsError(f"case {contract.id} already exists")
        (d / "evidence").mkdir(parents=True)
        self._write_json(d / "contract.json", contract.to_dict())
        self._write_json(d / "evidence" / "index.json", [])
        audit = AuditTrail()
        audit.append("contract_created", contract.to_dict(), at=at or _now())
        self._write_audit(d, audit)
        return d

    def load_contract(self, case_id: str) -> Contract:
        d = self.case_dir(case_id)
        data = json.loads((d / "contract.json").read_text())
        contract = contract_from_dict(data)
        if data.get("content_hash") != contract.content_hash():
            raise ValueError(f"contract {case_id} hash mismatch: "
                             "stored contract was altered")
        return contract

    def amend_contract(self, case_id: str, updated: Contract,
                       reason: str, at: str | None = None) -> Contract:
        current = self.load_contract(case_id)
        if updated.id != case_id:
            raise ValueError("amended contract id must match case id")
        errors = validate_contract(updated)
        if errors:
            raise ValueError("invalid contract: " + "; ".join(errors))
        d = self.case_dir(case_id)
        shutil.copyfile(d / "contract.json",
                        d / f"contract.v{current.version}.json")
        updated.version = current.version + 1
        self._write_json(d / "contract.json", updated.to_dict())
        audit = self.load_audit(case_id)
        audit.append("contract_amended",
                     {"from_version": current.version,
                      "to_version": updated.version,
                      "from_hash": current.content_hash(),
                      "to_hash": updated.content_hash(),
                      "reason": reason}, at=at or _now())
        self._write_audit(d, audit)
        return updated

    # --- evidence ------------------------------------------------------
    def _evidence_index(self, case_id: str) -> list[dict]:
        p = self.case_dir(case_id) / "evidence" / "index.json"
        return json.loads(p.read_text()) if p.exists() else []

    def add_evidence(self, case_id: str, type: str, data: bytes,
                     source: str, metadata: dict | None = None,
                     captured_at: str | None = None) -> EvidenceRecord:
        with self._locked(case_id):
            return self._add_evidence_locked(case_id, type, data, source,
                                             metadata, captured_at)

    def _add_evidence_locked(self, case_id: str, type: str, data: bytes,
                             source: str, metadata: dict | None = None,
                             captured_at: str | None = None) -> EvidenceRecord:
        d = self.case_dir(case_id)
        if not d.exists():
            raise FileNotFoundError(f"case {case_id} does not exist")
        index = self._evidence_index(case_id)
        digest = sha256_hex(data)
        for existing in index:
            if existing["sha256"] == digest and existing["type"] == type:
                return EvidenceRecord(**existing)  # dedup: same bytes+type
        record = EvidenceRecord(
            id=f"EV-{len(index) + 1:04d}", type=type, source=source,
            sha256=digest, size_bytes=len(data),
            captured_at=captured_at or _now(), metadata=metadata or {})
        self._write_bytes(d / "evidence" / f"{record.id}.bin", data)
        index.append(record.to_dict())
        self._write_json(d / "evidence" / "index.json", index)
        audit = self.load_audit(case_id)
        audit.append("evidence_captured", record.to_dict(),
                     at=captured_at or _now())
        self._write_audit(d, audit)
        return record

    def add_evidence_file(self, case_id: str, type: str, path: Path | str,
                          source: str, metadata: dict | None = None,
                          captured_at: str | None = None) -> EvidenceRecord:
        return self.add_evidence(case_id, type, Path(path).read_bytes(),
                                 source, metadata, captured_at)

    def evidence_records(self, case_id: str) -> list[EvidenceRecord]:
        return [EvidenceRecord(**r) for r in self._evidence_index(case_id)]

    def evidence_blob(self, case_id: str, evidence_id: str) -> bytes:
        validate_id(evidence_id, "evidence id")
        return (self.case_dir(case_id) / "evidence"
                / f"{evidence_id}.bin").read_bytes()

    def verify_evidence(self, case_id: str) -> list[dict]:
        """Re-hash every artifact from disk; index alone is never trusted."""
        results = []
        for record in self.evidence_records(case_id):
            p = self.case_dir(case_id) / "evidence" / f"{record.id}.bin"
            if not p.exists():
                results.append({"id": record.id, "type": record.type,
                                "ok": False, "detail": "artifact missing"})
                continue
            data = p.read_bytes()
            ok = (sha256_hex(data) == record.sha256
                  and len(data) == record.size_bytes)
            results.append({"id": record.id, "type": record.type, "ok": ok,
                            "detail": "hash match" if ok else "HASH MISMATCH"})
        return results

    # --- audit ---------------------------------------------------------
    def load_audit(self, case_id: str) -> AuditTrail:
        audit = AuditTrail()
        p = self.case_dir(case_id) / "audit.jsonl"
        if p.exists():
            audit.entries = [json.loads(line)
                             for line in p.read_text().splitlines() if line]
        return audit

    def _write_audit(self, case_dir: Path, audit: AuditTrail) -> None:
        self._write_bytes(case_dir / "audit.jsonl",
                          (audit.to_jsonl() + "\n").encode())

    # --- checkpoint ----------------------------------------------------
    def append_audit(self, case_id: str, event: str, payload: dict,
                     at: str | None = None) -> dict:
        audit = self.load_audit(case_id)
        entry = audit.append(event, payload, at=at or _now())
        self._write_audit(self.case_dir(case_id), audit)
        return entry

    def checkpoint(self, case_id: str) -> dict:
        """Root hash over the whole case manifest: contract, evidence
        bytes on disk, every case artifact JSON, and the audit head.
        Publishing this value outside the store (repo, demo, message)
        makes a whole-history rewrite detectable. This is a local root
        hash, not a signature; external publication is what anchors it."""
        import hashlib
        contract = self.load_contract(case_id)
        audit = self.load_audit(case_id)
        d = self.case_dir(case_id)
        artifacts = {}
        for name in ("dispute.json", "verification.json", "verdict.json",
                     "visual_inspection.json", "notes.json"):
            p = d / name
            if p.exists():
                artifacts[name] = sha256_hex(p.read_bytes())
        material = {
            "case_id": case_id,
            "contract_hash": contract.content_hash(),
            "evidence": {r.id: sha256_hex(self.evidence_blob(case_id, r.id))
                         for r in self.evidence_records(case_id)},
            "artifacts": artifacts,
            "audit_entries": len(audit.entries),
            "audit_head": audit.entries[-1]["hash"] if audit.entries else None,
            "audit_chain_valid": audit.verify_chain(),
        }
        root = hashlib.sha256(json.dumps(
            material, sort_keys=True).encode()).hexdigest()
        return {**material, "root_hash": root}

    def verify_checkpoint(self, case_id: str, published_root: str) -> bool:
        # A broken internal chain invalidates the checkpoint even if the
        # head hash and entry count were preserved.
        if not self.load_audit(case_id).verify_chain():
            return False
        return self.checkpoint(case_id)["root_hash"] == published_root

    # --- dispute / verdict (Stage 2/3 build on these) ------------------
    def save_json(self, case_id: str, name: str, payload: dict) -> None:
        if not _FILE_RE.match(name or "") or ".." in name:
            raise ValueError(f"invalid file name: {name!r}")
        self._write_json(self.case_dir(case_id) / name, payload)

    def load_json(self, case_id: str, name: str) -> dict | None:
        if not _FILE_RE.match(name or "") or ".." in name:
            raise ValueError(f"invalid file name: {name!r}")
        p = self.case_dir(case_id) / name
        return json.loads(p.read_text()) if p.exists() else None

    @staticmethod
    def _write_bytes(path: Path, data: bytes) -> None:
        """Atomic write: temp file in the same directory, fsync, rename.
        A crash mid-write never leaves a torn artifact behind."""
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    @classmethod
    def _write_json(cls, path: Path, payload) -> None:
        cls._write_bytes(
            path, (json.dumps(payload, indent=2, sort_keys=True) + "\n").encode())
