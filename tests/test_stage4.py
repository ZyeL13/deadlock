#!/usr/bin/env python3
"""Stage 4 tests: visual inspector integration. Fake inspectors only."""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from deadlock import visual
from deadlock.contract import AcceptanceCriterion, Contract
from deadlock.store import CaseStore

GOOD = {
    "app_name_and_version": "Grass v2.4.0", "platform": "Termux ARM64",
    "rust_tests_passed": 238, "go_tests_passed": 21,
    "harness_passed": 573, "harness_leak_fail": 0,
    "out_of_claim_ulimit": "ulimit <= 32", "fallback_ratio": "2/3",
    "overall_result_line": "RESULT: ALL CHECKS PASSED",
    "visible_failures": [], "_model": "fake", "_usage": {},
}


def setup_case(tmp):
    store = CaseStore(tmp)
    store.create_case(Contract(
        id="TEST-4", title="t", scope="s", executor="builder",
        challenger="auditor",
        criteria=[AcceptanceCriterion("AC-1", "phone",
                                      ["phone_verification"])]))
    store.add_evidence("TEST-4", "phone_verification", b"\xff\xd8fakejpeg",
                       "screenshot")
    return store


def test_good_extraction_all_markers_match():
    with tempfile.TemporaryDirectory() as tmp:
        store = setup_case(tmp)
        result = visual.inspect_evidence(
            store, "TEST-4", "EV-0001", inspector=lambda b: dict(GOOD))
        assert result["all_markers_match"] and not result["schema_errors"]
        assert store.load_json("TEST-4", "visual_inspection.json")
        audit = store.load_audit("TEST-4")
        assert audit.verify_chain()
        assert audit.entries[-1]["event"] == "visual_inspection"


def test_mismatch_is_flagged_not_reconciled():
    with tempfile.TemporaryDirectory() as tmp:
        store = setup_case(tmp)
        bad = dict(GOOD, rust_tests_passed=200,
                   overall_result_line="RESULT: FAILED")
        result = visual.inspect_evidence(
            store, "TEST-4", "EV-0001", inspector=lambda b: bad)
        assert not result["all_markers_match"]
        failed = [c["field"] for c in result["cross_checks"]
                  if not c["match"]]
        assert "rust_tests_passed" in failed
        assert "overall_result_line" in failed


def test_invalid_schema_recorded():
    with tempfile.TemporaryDirectory() as tmp:
        store = setup_case(tmp)
        result = visual.inspect_evidence(
            store, "TEST-4", "EV-0001",
            inspector=lambda b: {"app_name_and_version": "Grass v2.4.0"})
        assert result["extraction"] is None
        assert result["schema_errors"]
        assert not result["all_markers_match"]


def test_tampered_evidence_refused():
    with tempfile.TemporaryDirectory() as tmp:
        store = setup_case(tmp)
        blob = Path(tmp) / "cases" / "TEST-4" / "evidence" / "EV-0001.bin"
        blob.write_bytes(b"altered screenshot bytes")
        try:
            visual.inspect_evidence(store, "TEST-4", "EV-0001",
                                    inspector=lambda b: dict(GOOD))
            raise AssertionError("tampered evidence inspected")
        except ValueError as e:
            assert "integrity" in str(e)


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
