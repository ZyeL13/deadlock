"""Verdict (spike): exactly three outcomes, fully traceable.

ACCEPTED / REJECTED / NEEDS EVIDENCE.

Hard rule: a failed deterministic check (missing or altered evidence,
contradicted claim) forces NEEDS EVIDENCE or REJECTED per the check kind —
the AI Arbiter cannot override it. The arbiter only decides semantic
disputes when deterministic checks pass. Uncertain evidence produces an
inconclusive verdict, never fabricated certainty.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass

OUTCOMES = ("ACCEPTED", "REJECTED", "NEEDS EVIDENCE")


@dataclass
class Verdict:
    outcome: str
    contract_id: str
    contract_hash: str
    evidence_refs: list[str]
    deterministic_checks: list[dict]
    ai_analysis: dict | None
    confidence: float
    uncertainty: str
    rationale: str
    decided_at: str

    def validate(self) -> list[str]:
        errors = []
        if self.outcome not in OUTCOMES:
            errors.append(f"outcome must be one of {OUTCOMES}")
        if not (0.0 <= self.confidence <= 1.0):
            errors.append("confidence must be within [0, 1]")
        if not self.rationale.strip():
            errors.append("rationale must not be empty")
        if not self.contract_hash:
            errors.append("contract_hash is required for traceability")
        failed = [c for c in self.deterministic_checks if not c["passed"]]
        if failed and self.outcome == "ACCEPTED":
            errors.append("ACCEPTED is impossible with failed deterministic checks")
        return errors

    def to_dict(self) -> dict:
        return {
            "outcome": self.outcome,
            "contract_id": self.contract_id,
            "contract_hash": self.contract_hash,
            "evidence_refs": self.evidence_refs,
            "deterministic_checks": self.deterministic_checks,
            "ai_analysis": self.ai_analysis,
            "confidence": self.confidence,
            "uncertainty": self.uncertainty,
            "rationale": self.rationale,
            "decided_at": self.decided_at,
        }

    def reproducibility_hash(self) -> str:
        """Hash of everything except timestamps: same case, same hash."""
        body = self.to_dict()
        body.pop("decided_at")
        canonical = json.dumps(body, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode()).hexdigest()
