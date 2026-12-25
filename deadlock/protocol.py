"""Stage 2: Verification + Dispute Protocol over the persistent store.

Gate: dispute reproducible — the same case state always produces the
same verification report hash (timestamps excluded), objections without
evidence references are rejected by the protocol, and rounds are capped.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone

from .dispute import MAX_ROUNDS, Dispute, Objection
from .evidence import EvidenceRecord, sha256_hex
from .store import CaseStore
from .verify import run_all_checks


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class PersistentVault:
    """EvidenceVault interface backed by CaseStore disk bytes."""

    def __init__(self, store: CaseStore, case_id: str):
        self.store = store
        self.case_id = case_id
        self._records = store.evidence_records(case_id)

    def by_type(self, type: str) -> list[EvidenceRecord]:
        return [r for r in self._records if r.type == type]

    def all_records(self) -> list[EvidenceRecord]:
        return list(self._records)

    def blob(self, evidence_id: str) -> bytes | None:
        try:
            return self.store.evidence_blob(self.case_id, evidence_id)
        except FileNotFoundError:
            return None

    def verify_integrity(self, evidence_id: str) -> bool:
        record = next((r for r in self._records if r.id == evidence_id), None)
        data = self.blob(evidence_id)
        if record is None or data is None:
            return False
        if not (sha256_hex(data) == record.sha256
                and len(data) == record.size_bytes):
            return False
        # Index record must match its evidence_captured audit payload:
        # relabeling type/source/metadata in the index fails integrity.
        for entry in self.store.load_audit(self.case_id).entries:
            if entry.get("event") == "evidence_captured" \
                    and entry.get("payload", {}).get("id") == evidence_id:
                payload = entry["payload"]
                return (payload.get("type") == record.type
                        and payload.get("source") == record.source
                        and payload.get("sha256") == record.sha256
                        and payload.get("metadata", {}) == record.metadata)
        return False  # no capture entry: not trustworthy evidence


def verification_report(store: CaseStore, case_id: str,
                        claims: list[str]) -> dict:
    contract = store.load_contract(case_id)
    vault = PersistentVault(store, case_id)
    checks = run_all_checks(contract, vault, claims)
    body = {
        "case_id": case_id,
        "contract_hash": contract.content_hash(),
        "contract_version": contract.version,
        "evidence": [{"id": r.id, "type": r.type, "sha256": r.sha256}
                     for r in vault.all_records()],
        "checks": [c.to_dict() for c in checks],
        "passed": sum(c.passed for c in checks),
        "total": len(checks),
        "all_passed": bool(checks) and all(c.passed for c in checks),
    }
    canonical = json.dumps(body, sort_keys=True, separators=(",", ":"))
    body["report_hash"] = hashlib.sha256(canonical.encode()).hexdigest()
    return body


def run_verification(store: CaseStore, case_id: str,
                     at: str | None = None) -> dict:
    dispute = load_dispute(store, case_id)
    claims = dispute.executor_claims if dispute else []
    report = verification_report(store, case_id, claims)
    store.save_json(case_id, "verification.json",
                    {**report, "verified_at": at or _now()})
    store.append_audit(case_id, "verification_run",
                       {"report_hash": report["report_hash"],
                        "passed": report["passed"],
                        "total": report["total"],
                        "all_passed": report["all_passed"]},
                       at=at or _now())
    return report


# --- dispute lifecycle ---------------------------------------------------

def _dispute_to_dict(dispute: Dispute, status: str) -> dict:
    return {
        "contract_id": dispute.contract_id,
        "executor_claims": dispute.executor_claims,
        "objections": [o.to_dict() for o in dispute.objections],
        "current_round": dispute.current_round,
        "max_rounds": MAX_ROUNDS,
        "status": status,
    }


def load_dispute(store: CaseStore, case_id: str) -> Dispute | None:
    data = store.load_json(case_id, "dispute.json")
    if not data:
        return None
    dispute = Dispute(contract_id=data["contract_id"],
                      executor_claims=data.get("executor_claims", []),
                      current_round=data.get("current_round", 1))
    dispute.objections = [Objection(**o) for o in data.get("objections", [])]
    return dispute


def open_dispute(store: CaseStore, case_id: str, claims: list[str],
                 at: str | None = None) -> Dispute:
    if load_dispute(store, case_id) is not None:
        raise FileExistsError(f"dispute for {case_id} already open")
    dispute = Dispute(contract_id=case_id, executor_claims=list(claims))
    store.save_json(case_id, "dispute.json",
                    _dispute_to_dict(dispute, "open"))
    store.append_audit(case_id, "dispute_opened",
                       {"claims": list(claims)}, at=at or _now())
    return dispute


def raise_objection(store: CaseStore, case_id: str, by: str,
                    statement: str, evidence_refs: list[str],
                    at: str | None = None) -> Objection:
    dispute = load_dispute(store, case_id)
    if dispute is None:
        raise FileNotFoundError(f"no dispute open for {case_id}")
    known = {r.id for r in store.evidence_records(case_id)}
    objection = dispute.raise_objection(by, statement, evidence_refs, known)
    store.save_json(case_id, "dispute.json",
                    _dispute_to_dict(dispute, "open"))
    store.append_audit(case_id, "objection_raised", objection.to_dict(),
                       at=at or _now())
    return objection


def advance_round(store: CaseStore, case_id: str,
                  at: str | None = None) -> int:
    dispute = load_dispute(store, case_id)
    if dispute is None:
        raise FileNotFoundError(f"no dispute open for {case_id}")
    dispute.advance_round()
    store.save_json(case_id, "dispute.json",
                    _dispute_to_dict(dispute, "open"))
    store.append_audit(case_id, "round_advanced",
                       {"current_round": dispute.current_round},
                       at=at or _now())
    return dispute.current_round
