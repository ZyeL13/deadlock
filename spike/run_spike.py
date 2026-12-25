"""DEADLOCK feasibility spike: one case, contract → verdict, three ways.

Scenarios:
  A clean     — all evidence valid, semantic dispute → arbiter decides
  B tampered  — test report altered after capture → NEEDS EVIDENCE,
                arbiter is NOT consulted (deterministic failure is final)
  C missing   — required evidence absent → NEEDS EVIDENCE

Plus a reproducibility check: scenario A run twice must produce the
identical verdict hash (timestamps excluded).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from deadlock.arbiter import MockArbiter
from deadlock.audit import AuditTrail
from deadlock.dispute import Dispute
from deadlock.verdict import Verdict
from deadlock.verify import run_all_checks
from spike.case_payment_api import (
    CHALLENGER_OBJECTION, EXECUTOR_CLAIMS, FIXED_TIME,
    build_contract, build_vault,
)


def run_case(scenario: str) -> tuple[Verdict, AuditTrail]:
    contract = build_contract()
    audit = AuditTrail()
    audit.append("contract_created", contract.to_dict(), at=FIXED_TIME)

    if scenario == "missing":
        vault = build_vault(include={"code_diff", "logs",
                                     "screenshot_before", "screenshot_after"})
    else:
        vault = build_vault()
    for record in vault.all_records():
        audit.append("evidence_captured", record.to_dict(), at=FIXED_TIME)

    if scenario == "tampered":
        report = vault.by_type("test_report")[0]
        vault.tamper_for_test(report.id, b'{"suite":"payments","total":42,'
                                         b'"passed":42,"failed":0,"forged":true}')
        audit.append("evidence_altered_after_capture",
                     {"evidence_id": report.id}, at=FIXED_TIME)

    dispute = Dispute(contract_id=contract.id, executor_claims=EXECUTOR_CLAIMS)
    audit.append("executor_claim", {"claims": EXECUTOR_CLAIMS}, at=FIXED_TIME)
    log_record = vault.by_type("logs")[0]
    objection = dispute.raise_objection(
        by=contract.challenger, statement=CHALLENGER_OBJECTION,
        evidence_refs=[log_record.id],
        known_evidence_ids={r.id for r in vault.all_records()})
    audit.append("objection_raised", objection.to_dict(), at=FIXED_TIME)

    checks = run_all_checks(contract, vault, EXECUTOR_CLAIMS)
    audit.append("deterministic_checks",
                 {"results": [c.to_dict() for c in checks]}, at=FIXED_TIME)
    failed = [c for c in checks if not c.passed]

    if failed:
        # Deterministic failure is final. The arbiter is not consulted and
        # cannot override missing or altered evidence.
        verdict = Verdict(
            outcome="NEEDS EVIDENCE",
            contract_id=contract.id,
            contract_hash=contract.content_hash(),
            evidence_refs=[r.id for r in vault.all_records()],
            deterministic_checks=[c.to_dict() for c in checks],
            ai_analysis=None,
            confidence=1.0,
            uncertainty="None about the failure itself; the underlying task "
                        "outcome is undecided until valid evidence is supplied.",
            rationale="Deterministic verification failed: "
                      + "; ".join(c.detail for c in failed),
            decided_at=FIXED_TIME,
        )
    else:
        case = {
            "contract": contract.to_dict(),
            "evidence": [r.to_dict() for r in vault.all_records()],
            "dispute": {"claims": EXECUTOR_CLAIMS,
                        "objections": [o.to_dict() for o in dispute.objections]},
            "deterministic_checks": [c.to_dict() for c in checks],
        }
        analysis = MockArbiter().analyze(case)
        audit.append("ai_analysis", analysis, at=FIXED_TIME)
        verdict = Verdict(
            outcome=analysis["recommendation"],
            contract_id=contract.id,
            contract_hash=contract.content_hash(),
            evidence_refs=[r.id for r in vault.all_records()],
            deterministic_checks=[c.to_dict() for c in checks],
            ai_analysis=analysis,
            confidence=analysis["confidence"],
            uncertainty=analysis["uncertainty"],
            rationale=" ".join(analysis["reasoning"]),
            decided_at=FIXED_TIME,
        )

    errors = verdict.validate()
    if errors:
        raise AssertionError(f"invalid verdict: {errors}")
    audit.append("verdict", verdict.to_dict(), at=FIXED_TIME)
    assert audit.verify_chain(), "audit chain broken"
    return verdict, audit


def main() -> None:
    for scenario in ("clean", "tampered", "missing"):
        verdict, audit = run_case(scenario)
        checks = verdict.deterministic_checks
        print(f"\n=== Scenario {scenario.upper()} — CASE #{verdict.contract_id} ===")
        print(f"checks: {sum(c['passed'] for c in checks)}/{len(checks)} passed")
        for c in checks:
            if not c["passed"]:
                print(f"  FAIL {c['name']}: {c['detail']}")
        print(f"verdict: {verdict.outcome} (confidence {verdict.confidence})")
        print(f"arbiter consulted: {verdict.ai_analysis is not None}")
        print(f"audit entries: {len(audit.entries)}, chain valid: {audit.verify_chain()}")
        print(f"verdict reproducibility hash: {verdict.reproducibility_hash()[:16]}…")

    first, _ = run_case("clean")
    second, _ = run_case("clean")
    same = first.reproducibility_hash() == second.reproducibility_hash()
    print(f"\nreproducibility: clean case twice → identical verdict hash: {same}")
    assert same

    out = Path(__file__).parent / "verdict-clean.json"
    out.write_text(json.dumps(first.to_dict(), indent=2))
    print(f"clean verdict written to {out}")


if __name__ == "__main__":
    main()
