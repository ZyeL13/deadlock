#!/usr/bin/env python3
"""Stage 2 tests: verification + dispute protocol, reproducibility gate."""
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from deadlock import protocol
from deadlock.contract import AcceptanceCriterion, Contract
from deadlock.store import CaseStore


def setup_case(tmp):
    store = CaseStore(tmp)
    store.create_case(Contract(
        id="TEST-2", title="t", scope="s", executor="builder",
        challenger="auditor",
        criteria=[AcceptanceCriterion("AC-1", "tests", ["test_report"])]))
    store.add_evidence("TEST-2", "test_report",
                       json.dumps({"total": 10, "passed": 10,
                                   "failed": 0}).encode(), "ci")
    return store


def test_verification_reproducible():
    with tempfile.TemporaryDirectory() as tmp:
        store = setup_case(tmp)
        protocol.open_dispute(store, "TEST-2", ["all tests passed"])
        r1 = protocol.run_verification(store, "TEST-2")
        r2 = protocol.run_verification(store, "TEST-2")
        assert r1["report_hash"] == r2["report_hash"]
        assert r1["all_passed"] and r1["passed"] == r1["total"]


def test_verification_detects_tamper_and_changes_hash():
    with tempfile.TemporaryDirectory() as tmp:
        store = setup_case(tmp)
        protocol.open_dispute(store, "TEST-2", ["all tests passed"])
        before = protocol.run_verification(store, "TEST-2")
        blob = Path(tmp) / "cases" / "TEST-2" / "evidence" / "EV-0001.bin"
        blob.write_bytes(json.dumps({"total": 10, "passed": 9,
                                     "failed": 1}).encode())
        after = protocol.run_verification(store, "TEST-2")
        assert not after["all_passed"]
        assert after["report_hash"] != before["report_hash"]


def test_objection_requires_known_evidence():
    with tempfile.TemporaryDirectory() as tmp:
        store = setup_case(tmp)
        protocol.open_dispute(store, "TEST-2", ["claim"])
        for refs in ([], ["EV-9999"]):
            try:
                protocol.raise_objection(store, "TEST-2", "auditor",
                                         "nope", refs)
                raise AssertionError(f"refs {refs} admitted")
            except ValueError:
                pass
        obj = protocol.raise_objection(store, "TEST-2", "auditor",
                                       "grounded", ["EV-0001"])
        assert obj.id == "OBJ-001" and obj.round == 1


def test_round_cap_enforced():
    with tempfile.TemporaryDirectory() as tmp:
        store = setup_case(tmp)
        protocol.open_dispute(store, "TEST-2", ["claim"])
        for _ in range(3):
            protocol.advance_round(store, "TEST-2")
        try:
            protocol.raise_objection(store, "TEST-2", "auditor",
                                     "too late", ["EV-0001"])
            raise AssertionError("round cap not enforced")
        except ValueError as e:
            assert "cap" in str(e)


def test_dispute_and_audit_persist():
    with tempfile.TemporaryDirectory() as tmp:
        store = setup_case(tmp)
        protocol.open_dispute(store, "TEST-2", ["all tests passed"])
        protocol.raise_objection(store, "TEST-2", "auditor", "check",
                                 ["EV-0001"])
        protocol.run_verification(store, "TEST-2")
        fresh = CaseStore(tmp)
        dispute = protocol.load_dispute(fresh, "TEST-2")
        assert dispute.executor_claims == ["all tests passed"]
        assert len(dispute.objections) == 1
        audit = fresh.load_audit("TEST-2")
        assert audit.verify_chain()
        events = [e["event"] for e in audit.entries]
        assert events == ["contract_created", "evidence_captured",
                          "dispute_opened", "objection_raised",
                          "verification_run"]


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
