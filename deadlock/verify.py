"""Verification Engine (spike): deterministic checks, no LLM opinions.

Checks, in order:
1. Every evidence type the contract requires is present.
2. Every artifact's integrity hash still matches its stored bytes.
3. Test reports parse and satisfy the criterion they evidence.
4. Executor claims are consistent with the artifacts (e.g. "all tests
   passed" vs. the actual test report).

A failed check is a fact. The AI Arbiter may not override it.
"""
from __future__ import annotations

import json
from dataclasses import dataclass

from .contract import Contract
from .evidence import EvidenceVault


@dataclass
class CheckResult:
    name: str
    passed: bool
    detail: str
    evidence_refs: list[str]

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "passed": self.passed,
            "detail": self.detail,
            "evidence_refs": self.evidence_refs,
        }


def check_required_evidence(contract: Contract, vault: EvidenceVault) -> list[CheckResult]:
    results = []
    for criterion in contract.criteria:
        for ev_type in criterion.required_evidence:
            found = vault.by_type(ev_type)
            results.append(CheckResult(
                name=f"required_evidence:{criterion.id}:{ev_type}",
                passed=bool(found),
                detail=(f"{len(found)} artifact(s) of type '{ev_type}' present"
                        if found else
                        f"missing required evidence type '{ev_type}' for criterion {criterion.id}"),
                evidence_refs=[r.id for r in found],
            ))
    return results


def check_integrity(vault: EvidenceVault) -> list[CheckResult]:
    results = []
    for record in vault.all_records():
        ok = vault.verify_integrity(record.id)
        results.append(CheckResult(
            name=f"integrity:{record.id}",
            passed=ok,
            detail=(f"sha256 matches capture ({record.sha256[:12]}…)"
                    if ok else
                    f"INTEGRITY FAILURE: stored bytes no longer match captured sha256 {record.sha256[:12]}…"),
            evidence_refs=[record.id],
        ))
    return results


def check_test_reports(vault: EvidenceVault) -> list[CheckResult]:
    results = []
    for record in vault.by_type("test_report"):
        blob = vault.blob(record.id) or b""
        try:
            report = json.loads(blob.decode())
            total, passed, failed = report["total"], report["passed"], report["failed"]
        except (ValueError, KeyError, UnicodeDecodeError) as exc:
            results.append(CheckResult(
                name=f"test_report:{record.id}", passed=False,
                detail=f"unparseable test report: {exc}", evidence_refs=[record.id]))
            continue
        ok = failed == 0 and passed == total and total > 0
        results.append(CheckResult(
            name=f"test_report:{record.id}", passed=ok,
            detail=f"{passed}/{total} passed, {failed} failed",
            evidence_refs=[record.id]))
    return results


def check_claim_consistency(claims: list[str], vault: EvidenceVault) -> list[CheckResult]:
    """Flag executor claims contradicted by artifacts. Deterministic only:
    a claim is checked against parsed evidence, never against another claim."""
    results = []
    for claim in claims:
        lowered = claim.lower()
        if "all tests passed" in lowered or "all tests pass" in lowered:
            reports = vault.by_type("test_report")
            if not reports:
                results.append(CheckResult(
                    name="claim_consistency:all_tests_passed", passed=False,
                    detail="claim 'all tests passed' has no test report evidence",
                    evidence_refs=[]))
                continue
            for record in reports:
                try:
                    report = json.loads((vault.blob(record.id) or b"").decode())
                    consistent = report["failed"] == 0 and report["passed"] == report["total"]
                except (ValueError, KeyError, UnicodeDecodeError):
                    consistent = False
                results.append(CheckResult(
                    name="claim_consistency:all_tests_passed", passed=consistent,
                    detail=("claim matches test report" if consistent
                            else "claim 'all tests passed' CONTRADICTED by test report"),
                    evidence_refs=[record.id]))
    return results


def run_all_checks(contract: Contract, vault: EvidenceVault,
                   claims: list[str]) -> list[CheckResult]:
    return (check_required_evidence(contract, vault)
            + check_integrity(vault)
            + check_test_reports(vault)
            + check_claim_consistency(claims, vault))
