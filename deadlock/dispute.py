"""Dispute Protocol (spike): claims, objections, bounded rounds.

Rules carried from production verifier discipline:
- Every objection must reference specific evidence. Unreferenced
  objections are rejected by the protocol, not debated.
- Rounds are capped; a dispute cannot loop forever.
- Agent statements are claims, never facts.
"""
from __future__ import annotations

from dataclasses import dataclass, field

MAX_ROUNDS = 3


@dataclass
class Objection:
    id: str
    by: str
    statement: str
    evidence_refs: list[str]
    round: int

    def to_dict(self) -> dict:
        return {"id": self.id, "by": self.by, "statement": self.statement,
                "evidence_refs": self.evidence_refs, "round": self.round}


@dataclass
class Dispute:
    contract_id: str
    executor_claims: list[str]
    objections: list[Objection] = field(default_factory=list)
    current_round: int = 1

    def raise_objection(self, by: str, statement: str,
                        evidence_refs: list[str],
                        known_evidence_ids: set[str]) -> Objection:
        if not evidence_refs:
            raise ValueError("objection must reference evidence; unreferenced objections are not admitted")
        unknown = [r for r in evidence_refs if r not in known_evidence_ids]
        if unknown:
            raise ValueError(f"objection references unknown evidence: {unknown}")
        if self.current_round > MAX_ROUNDS:
            raise ValueError(f"dispute round cap ({MAX_ROUNDS}) reached; no further objections")
        objection = Objection(
            id=f"OBJ-{len(self.objections) + 1:03d}",
            by=by, statement=statement,
            evidence_refs=list(evidence_refs), round=self.current_round)
        self.objections.append(objection)
        return objection

    def advance_round(self) -> None:
        self.current_round += 1
