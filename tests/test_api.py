#!/usr/bin/env python3
"""Agent integration interface tests."""
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from deadlock.api import DeadlockClient

FAKE = lambda s: {"outcome": "ACCEPTED", "confidence": 0.9,
                  "uncertainty": "u", "reasoning": ["r"],
                  "_model": "fake", "_usage": {}}


def make_client(tmp):
    admin = DeadlockClient(root=tmp)
    admin.register_actor("builder", "builder-secret")
    admin.register_actor("auditor", "auditor-secret")
    client = DeadlockClient(root=tmp, actor="builder",
                            secret="builder-secret")
    client.create_contract(
        "API-1", "t", "s", "builder", "auditor",
        [{"id": "AC-1", "description": "tests",
          "required_evidence": ["test_report"]}])
    return client


def test_full_flow():
    with tempfile.TemporaryDirectory() as tmp:
        client = make_client(tmp)
        ev = client.submit_evidence(
            "API-1", "test_report",
            json.dumps({"total": 5, "passed": 5, "failed": 0}).encode(),
            source="ci")
        client.raise_dispute("API-1", ["done"])
        auditor = DeadlockClient(root=tmp, actor="auditor", secret="auditor-secret")
        auditor.object("API-1", "prove it", [ev["id"]])
        verdict = client.request_verdict("API-1", arbiter=FAKE)
        assert verdict["outcome"] == "ACCEPTED"
        trail = client.get_audit_trail("API-1")
        assert trail["chain_valid"] and trail["checkpoint"]["root_hash"]


def test_objection_must_reference_real_evidence():
    with tempfile.TemporaryDirectory() as tmp:
        client = make_client(tmp)
        client.raise_dispute("API-1", ["done"])
        auditor = DeadlockClient(root=tmp, actor="auditor", secret="auditor-secret")
        try:
            auditor.object("API-1", "trust me", ["EV-9999"])
            raise AssertionError("unknown evidence ref admitted")
        except ValueError:
            pass


def test_missing_evidence_blocks_acceptance():
    with tempfile.TemporaryDirectory() as tmp:
        client = make_client(tmp)
        client.raise_dispute("API-1", ["done"])
        verdict = client.request_verdict("API-1", arbiter=FAKE)
        assert verdict["outcome"] == "NEEDS EVIDENCE"
        assert verdict["ai_analysis"] is None


def test_role_authorization_enforced():
    with tempfile.TemporaryDirectory() as tmp:
        client = make_client(tmp)
        auditor = DeadlockClient(root=tmp, actor="auditor", secret="auditor-secret")
        stranger = DeadlockClient(root=tmp, actor="mallory", secret="x")
        for bad_client, fn in (
                (auditor, lambda c: c.submit_evidence(
                    "API-1", "test_report", b"{}", "x")),
                (client, lambda c: c.object("API-1", "self-object", [])),
                (stranger, lambda c: c.raise_dispute("API-1", ["done"]))):
            try:
                fn(bad_client)
                raise AssertionError("unauthorized role action admitted")
            except PermissionError:
                pass

if __name__ == "__main__":
    tests = [(n, f) for n, f in sorted(globals().items())
             if n.startswith("test_")]
    failed = 0
    for name, fn in tests:
        try:
            fn()
            print(f"PASS {name}")
        except Exception as e:
            failed += 1
            print(f"FAIL {name}: {e}")
    print(f"\n{len(tests) - failed}/{len(tests)} tests passed")
    raise SystemExit(1 if failed else 0)

