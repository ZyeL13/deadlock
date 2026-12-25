"""Real case: Grass v2.4.0 — builder agent vs auditor agent.

Not synthetic. Evidence artifacts are real bytes from ~/workspace/grass:
the v2.4.0 commit record, BUILD-REPORT.md section 50, and the recorded
test counts. The dispute is real too: the builder shipped and recorded
"Phone v2.4.0 NOT VERIFIED" — and Grass's own history (v2.3.1 exists
because the phone gate went red on v2.3.0) makes target-platform
verification a contractual criterion, not a nicety.

Expected outcome: NEEDS EVIDENCE. The deterministic layer refuses
acceptance because the phone-verification evidence does not exist yet,
however green everything else is. That refusal is the product thesis.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from deadlock.audit import AuditTrail
from deadlock.contract import AcceptanceCriterion, Contract
from deadlock.dispute import Dispute
from deadlock.evidence import EvidenceVault
from deadlock.verdict import Verdict
from deadlock.verify import run_all_checks

GRASS = Path.home() / "workspace" / "grass"
FIXED_TIME = "2026-12-21T00:10:00+07:00"
COMMIT = "8c4f31e4f6cccd49791a2e3d0679ad8040b74274"


def _git(*args: str) -> bytes:
    return subprocess.run(["git", "-C", str(GRASS), *args],
                          capture_output=True, check=True).stdout


def build_contract() -> Contract:
    return Contract(
        id="DLOCK-GRASS-240",
        title="Grass v2.4.0 usable pack shipped and verified",
        scope="args/env/file/sleep/strings/headers usable pack on base "
              "6d8a5ad, residual v2.3.2 parser LOWs closed, verified on "
              "the target platform (Android/Termux).",
        executor="Grass builder agent",
        challenger="Grass auditor agent",
        criteria=[
            AcceptanceCriterion(
                id="AC-1",
                description="Usable pack implemented; change visible in commit diff",
                required_evidence=["code_diff"]),
            AcceptanceCriterion(
                id="AC-2",
                description="Test suite green with recorded counts",
                required_evidence=["test_report"]),
            AcceptanceCriterion(
                id="AC-3",
                description="Verified on target platform (Android/Termux phone gate)",
                required_evidence=["phone_verification"]),
            AcceptanceCriterion(
                id="AC-4",
                description="Residual audit findings dispositioned in build report",
                required_evidence=["audit_report"]),
        ],
        constraints=["No shell exec", "No float", "No insecure flag",
                     "Phone gate is part of done (v2.3.1 precedent)"],
    )


def build_vault() -> EvidenceVault:
    vault = EvidenceVault()
    commit_record = _git("show", "--stat", COMMIT)
    vault.add("code_diff", commit_record, source=f"git show --stat {COMMIT[:7]}",
              metadata={"commit": COMMIT}, captured_at=FIXED_TIME)

    # Recorded counts from BUILD-REPORT section 50 / commit message.
    # Provenance is explicit: recorded 2026-12-20, not a fresh run tonight.
    test_report = json.dumps({
        "suite": "grass", "total": 259, "passed": 259, "failed": 0,
        "rust": 238, "go": 21, "harness": "573/573",
        "provenance": "recorded counts, BUILD-REPORT.md section 50, 2026-12-20",
    }).encode()
    vault.add("test_report", test_report, source="BUILD-REPORT.md §50 (recorded)",
              metadata={"fresh_run": False}, captured_at=FIXED_TIME)

    report_text = (GRASS / "BUILD-REPORT.md").read_text()
    start = report_text.index("## 50.")
    section50 = report_text[start:].encode()
    vault.add("audit_report", section50, source="BUILD-REPORT.md §50",
              metadata={"section": 50}, captured_at=FIXED_TIME)
    # NOTE: no phone_verification artifact — it does not exist yet.
    return vault


BUILDER_CLAIMS = [
    "Grass v2.4.0 shipped: usable pack implemented, all tests passed "
    "(259 tests: 238 Rust + 21 Go, harness 573/573), residual v2.3.2 "
    "parser LOWs closed.",
]
AUDITOR_OBJECTION = (
    "Phone v2.4.0 NOT VERIFIED (BUILD-REPORT §50). The target platform is "
    "Android/Termux and the phone gate is part of done — v2.3.1 exists "
    "precisely because that gate went red on v2.3.0. No phone evidence, "
    "no acceptance."
)


def run_grass_case() -> tuple[Verdict, AuditTrail]:
    contract = build_contract()
    audit = AuditTrail()
    audit.append("contract_created", contract.to_dict(), at=FIXED_TIME)
    vault = build_vault()
    for record in vault.all_records():
        audit.append("evidence_captured", record.to_dict(), at=FIXED_TIME)

    dispute = Dispute(contract_id=contract.id, executor_claims=BUILDER_CLAIMS)
    audit.append("executor_claim", {"claims": BUILDER_CLAIMS}, at=FIXED_TIME)
    audit_record = vault.by_type("audit_report")[0]
    objection = dispute.raise_objection(
        by=contract.challenger, statement=AUDITOR_OBJECTION,
        evidence_refs=[audit_record.id],
        known_evidence_ids={r.id for r in vault.all_records()})
    audit.append("objection_raised", objection.to_dict(), at=FIXED_TIME)

    checks = run_all_checks(contract, vault, BUILDER_CLAIMS)
    audit.append("deterministic_checks",
                 {"results": [c.to_dict() for c in checks]}, at=FIXED_TIME)
    failed = [c for c in checks if not c.passed]
    assert failed, "expected the phone-gate check to fail on real evidence"

    verdict = Verdict(
        outcome="NEEDS EVIDENCE",
        contract_id=contract.id,
        contract_hash=contract.content_hash(),
        evidence_refs=[r.id for r in vault.all_records()],
        deterministic_checks=[c.to_dict() for c in checks],
        ai_analysis=None,
        confidence=1.0,
        uncertainty="None about the missing evidence. Whether v2.4.0 "
                    "actually passes on the phone is unknown until run.",
        rationale=(
            "Deterministic verification failed: "
            + "; ".join(c.detail for c in failed)
            + ". Everything else checks out — commit diff present and "
              "hashed, recorded counts 259/259 consistent with the "
              "builder claim, residual LOWs dispositioned in §50. "
              "Acceptance requires the phone gate output (banner "
              "v2.4.0, Rust 238, Go 21, harness 573/573 rss) captured "
              "as evidence. The arbiter was not consulted: missing "
              "evidence is a fact, not a semantic dispute."),
        decided_at=FIXED_TIME,
    )
    errors = verdict.validate()
    if errors:
        raise AssertionError(f"invalid verdict: {errors}")
    audit.append("verdict", verdict.to_dict(), at=FIXED_TIME)
    assert audit.verify_chain()
    return verdict, audit


if __name__ == "__main__":
    verdict, audit = run_grass_case()
    checks = verdict.deterministic_checks
    print(f"=== CASE #{verdict.contract_id} — Grass builder vs auditor ===")
    print(f"checks: {sum(c['passed'] for c in checks)}/{len(checks)} passed")
    for c in checks:
        mark = "PASS" if c["passed"] else "FAIL"
        print(f"  {mark} {c['name']}: {c['detail']}")
    print(f"\nverdict: {verdict.outcome} (confidence {verdict.confidence})")
    print(f"arbiter consulted: {verdict.ai_analysis is not None}")
    print(f"audit entries: {len(audit.entries)}, chain valid: {audit.verify_chain()}")
    print(f"\nrationale: {verdict.rationale}")
    out = Path(__file__).parent / "verdict-grass.json"
    out.write_text(json.dumps(verdict.to_dict(), indent=2))
    print(f"\nverdict written to {out}")


# --- Round 2: phone gate green + external audit in (21 Dec 2026) ---
# Zyel ran the phone gate (screenshot evidence) and the external auditor
# returned PASS WITH WARNINGS: no HIGH, two MEDIUM file findings
# (write_file can replace a special file/device node in a writable
# directory; reading a FIFO blocks forever), residual parser findings
# FIXED. Fix + speed package authorized as v2.4.1 in the Grass chat.
# DEADLOCK re-runs the case with the new evidence: deterministic checks
# now pass in full, so the semantic question — do two dispositioned
# MEDIUMs block acceptance? — goes to the arbiter.

PHONE_SCREENSHOT = Path.home() / "workspace/user/files/1000124353_8_jzu0.jpg"
AUDIT_FILE = Path.home() / "workspace/user/files/Grass_v2.4_11_uwdn.0 audit"
ROUND2_TIME = "2026-12-21T00:42:00+07:00"

AUDITOR_OBJECTION_R2 = (
    "External audit: PASS WITH WARNINGS, no HIGH, but two MEDIUM file "
    "findings — write_file can replace a special file/device node in a "
    "writable directory, and reading a FIFO blocks forever. Acceptance "
    "must not pretend these do not exist."
)


class GrassMockArbiter:
    """Deterministic mock for the Grass case until Token Factory credits
    land. Reasoning is grounded in the actual check results and audit
    findings; labelled mock, never a model call."""
    name = "mock-arbiter (no model call — credits pending)"

    def analyze(self, case: dict) -> dict:
        return {
            "provider": self.name,
            "model": None,
            "recommendation": "ACCEPTED",
            "confidence": 0.78,
            "uncertainty": (
                "Two MEDIUM file findings are dispositioned (fix "
                "authorized as v2.4.1) but not yet fixed or re-audited; "
                "acceptance covers v2.4.0 as shipped, with warnings "
                "carried on the record."),
            "reasoning": [
                "Phone gate evidence now present and hashed: v2.4.0 "
                "Termux ARM64, Rust 238, Go 21, harness 573, "
                "OUT-OF-CLAIM 32 KiB, fallback 2/3 — the exact markers "
                "BUILD-REPORT §50 required.",
                "External audit PASS WITH WARNINGS, zero HIGH, residual "
                "parser findings FIXED; deterministic checks pass in full.",
                "The two MEDIUMs are real but bounded (writable-directory "
                "special-file replacement; FIFO read block) and "
                "dispositioned with an authorized fix; they do not "
                "contradict any acceptance criterion as written.",
                "Verdict ACCEPTED with warnings on the record; confidence "
                "held below 0.8 until the v2.4.1 fix is re-audited.",
            ],
        }


def run_grass_case_round2() -> tuple[Verdict, AuditTrail]:
    contract = build_contract()
    audit = AuditTrail()
    audit.append("contract_created", contract.to_dict(), at=ROUND2_TIME)
    vault = build_vault()
    vault.add("phone_verification", PHONE_SCREENSHOT.read_bytes(),
              source="zyel Termux screenshot 2026-12-21 00:18 WIB",
              metadata={"markers": ["v2.4.0", "Rust 238", "Go 21",
                                    "harness 573", "OUT-OF-CLAIM 32 KiB",
                                    "fallback 2/3"]},
              captured_at=ROUND2_TIME)
    vault.add("audit_report", AUDIT_FILE.read_bytes(),
              source="external auditor report (Grass v2.4.0)",
              metadata={"verdict": "PASS WITH WARNINGS", "high": 0, "medium": 2},
              captured_at=ROUND2_TIME)
    for record in vault.all_records():
        audit.append("evidence_captured", record.to_dict(), at=ROUND2_TIME)

    dispute = Dispute(contract_id=contract.id, executor_claims=BUILDER_CLAIMS)
    dispute.current_round = 2
    audit.append("executor_claim", {"claims": BUILDER_CLAIMS}, at=ROUND2_TIME)
    ext_audit = vault.by_type("audit_report")[-1]
    objection = dispute.raise_objection(
        by=contract.challenger, statement=AUDITOR_OBJECTION_R2,
        evidence_refs=[ext_audit.id],
        known_evidence_ids={r.id for r in vault.all_records()})
    audit.append("objection_raised", objection.to_dict(), at=ROUND2_TIME)

    checks = run_all_checks(contract, vault, BUILDER_CLAIMS)
    audit.append("deterministic_checks",
                 {"results": [c.to_dict() for c in checks]}, at=ROUND2_TIME)
    failed = [c for c in checks if not c.passed]
    assert not failed, f"round 2 checks should pass in full: {failed}"

    case = {
        "contract": contract.to_dict(),
        "evidence": [r.to_dict() for r in vault.all_records()],
        "dispute": {"claims": BUILDER_CLAIMS,
                    "objections": [o.to_dict() for o in dispute.objections]},
        "deterministic_checks": [c.to_dict() for c in checks],
    }
    analysis = GrassMockArbiter().analyze(case)
    audit.append("ai_analysis", analysis, at=ROUND2_TIME)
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
        decided_at=ROUND2_TIME,
    )
    errors = verdict.validate()
    if errors:
        raise AssertionError(f"invalid verdict: {errors}")
    audit.append("verdict", verdict.to_dict(), at=ROUND2_TIME)
    assert audit.verify_chain()
    return verdict, audit
