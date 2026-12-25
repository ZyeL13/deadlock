"""Contract Engine (spike): task contracts with acceptance criteria.

A contract defines scope, acceptance criteria, the evidence each criterion
requires, and constraints. Contracts are versioned and content-hashed so a
verdict can reference exactly what was agreed.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field, asdict


@dataclass
class AcceptanceCriterion:
    id: str
    description: str
    required_evidence: list[str]  # evidence types, e.g. ["code_diff", "test_report"]


@dataclass
class Contract:
    id: str
    title: str
    scope: str
    executor: str
    challenger: str
    criteria: list[AcceptanceCriterion]
    constraints: list[str] = field(default_factory=list)
    version: int = 1

    def required_evidence_types(self) -> set[str]:
        types: set[str] = set()
        for c in self.criteria:
            types.update(c.required_evidence)
        return types

    def content_hash(self) -> str:
        canonical = json.dumps(asdict(self), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode()).hexdigest()

    def to_dict(self) -> dict:
        d = asdict(self)
        d["content_hash"] = self.content_hash()
        return d
