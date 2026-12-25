#!/usr/bin/env python3
"""Two external agents using DEADLOCK through the integration interface.

Builder agent claims a feature shipped; auditor agent disputes it.
Round 1 has no phone verification evidence, so the verdict is
NEEDS EVIDENCE and the arbiter is never consulted. Round 2 submits
the missing evidence and requests a new verdict.

Default run uses a labelled fake arbiter (no credits). Pass --live
to arbitrate with Nemotron via Nebius Token Factory
(NEBIUS_API_KEY must be set, or a local vault helper configured).
"""
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from deadlock.api import DeadlockClient

FAKE_ARBITER = lambda summary: {
    "outcome": "ACCEPTED", "confidence": 0.85,
    "uncertainty": "example arbiter; residual risk not assessed",
    "reasoning": ["deterministic checks pass", "evidence complete"],
    "_model": "example-fake", "_usage": {}}


def main():
    live = "--live" in sys.argv
    arbiter = None if live else FAKE_ARBITER
    with tempfile.TemporaryDirectory() as tmp:
        admin = DeadlockClient(root=tmp)
        admin.register_actor("builder-agent", "builder-secret")
        admin.register_actor("auditor-agent", "auditor-secret")
        builder = DeadlockClient(root=tmp, actor="builder-agent",
                                 secret="builder-secret")
        auditor = DeadlockClient(root=tmp, actor="auditor-agent",
                                 secret="auditor-secret")
        client = builder

        # Contract agreed before work starts.
        client.create_contract(
            case_id="DEMO-001", title="Ship export feature",
            scope="CSV export endpoint with tests and phone check",
            executor="builder-agent", challenger="auditor-agent",
            criteria=[
                {"id": "AC-1", "description": "test suite green",
                 "required_evidence": ["test_report"]},
                {"id": "AC-2", "description": "verified on phone",
                 "required_evidence": ["phone_verification"]},
            ])

        # Builder submits what it has and claims done.
        report = client.submit_evidence(
            "DEMO-001", "test_report",
            json.dumps({"total": 42, "passed": 42, "failed": 0}).encode(),
            source="builder-agent ci")
        print(f"builder submitted {report['id']} (test_report)")

        # Auditor disputes: phone proof is missing.
        builder.raise_dispute(
            "DEMO-001", claims=["export feature shipped and verified"])
        auditor.object(
            "DEMO-001",
            "No phone verification evidence exists; AC-2 is unproven.",
            [report["id"]])
        verdict = client.request_verdict("DEMO-001", arbiter=arbiter)
        print(f"round 1 verdict: {verdict['outcome']} "
              f"(arbiter consulted: {verdict['ai_analysis'] is not None})")

        # Builder produces the missing evidence; new verdict requested.
        builder.advance_round("DEMO-001")
        shot = builder.submit_evidence(
            "DEMO-001", "phone_verification",
            b"\xff\xd8phone-screenshot-bytes", source="builder-agent phone")
        print(f"builder submitted {shot['id']} (phone_verification)")
        verdict = client.request_verdict("DEMO-001", arbiter=arbiter)
        print(f"round 2 verdict: {verdict['outcome']} "
              f"confidence {verdict['confidence']}")

        trail = client.get_audit_trail("DEMO-001")
        print(f"audit chain valid: {trail['chain_valid']} "
              f"({len(trail['entries'])} entries)")
        print(f"checkpoint root: {trail['checkpoint']['root_hash'][:16]}…")


if __name__ == "__main__":
    main()
