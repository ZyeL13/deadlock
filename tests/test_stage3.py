#!/usr/bin/env python3
"""Stage 3 tests: arbiter integration, structured verdict gate.
Fake arbiters only — no network, no credits burned."""
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from deadlock import arbiter_service, protocol
from deadlock.contract import AcceptanceCriterion, Contract
from deadlock.store import CaseStore


def setup_case(tmp, with_evidence=True):
    store = CaseStore(tmp)
    store.create_case(Contract(
        id="TEST-3", title="t", scope="s", executor="builder",
        challenger="auditor",
        criteria=[AcceptanceCriterion("AC-1", "tests", ["test_report"])]))
    if with_evidence:
        store.add_evidence("TEST-3", "test_report",
                           json.dumps({"total": 10, "passed": 10,
                                       "failed": 0}).encode(), "ci")
    protocol.open_dispute(store, "TEST-3", ["all tests passed"])
    return store


def test_failed_checks_skip_arbiter():
    with tempfile.TemporaryDirectory() as tmp:
        store = setup_case(tmp, with_evidence=False)
        called = []
        verdict = arbiter_service.decide(
            store, "TEST-3", arbiter=lambda s: called.append(s))
        assert verdict.outcome == "NEEDS EVIDENCE"
        assert verdict.ai_analysis is None and not called
        assert "required_evidence" in verdict.rationale


def test_valid_arbiter_acceptance_saved():
    with tempfile.TemporaryDirectory() as tmp:
        store = setup_case(tmp)
        fake = lambda s: {"outcome": "ACCEPTED", "confidence": 0.85,
                          "uncertainty": "minor residual risk",
                          "reasoning": ["checks pass", "evidence complete"],
                          "_model": "fake", "_usage": {"total_tokens": 1}}
        verdict = arbiter_service.decide(store, "TEST-3", arbiter=fake)
        assert verdict.outcome == "ACCEPTED" and verdict.confidence == 0.85
        saved = store.load_json("TEST-3", "verdict.json")
        assert saved["outcome"] == "ACCEPTED"
        assert saved["reproducibility_hash"] == verdict.reproducibility_hash()
        audit = store.load_audit("TEST-3")
        assert audit.verify_chain()
        assert audit.entries[-1]["event"] == "verdict_recorded"


def test_invalid_arbiter_output_falls_back():
    with tempfile.TemporaryDirectory() as tmp:
        store = setup_case(tmp)
        for bad in ({"outcome": "MAYBE", "confidence": 2,
                     "uncertainty": "", "reasoning": []},
                    "not json at all",
                    {"outcome": "ACCEPTED"}):
            verdict = arbiter_service.decide(
                store, "TEST-3", arbiter=lambda s, b=bad: b)
            assert verdict.outcome == "NEEDS EVIDENCE"
            assert verdict.ai_analysis["raw_invalid"] is True


def test_arbiter_exception_is_inconclusive_not_crash():
    with tempfile.TemporaryDirectory() as tmp:
        store = setup_case(tmp)
        def boom(summary):
            raise RuntimeError("network down")
        verdict = arbiter_service.decide(store, "TEST-3", arbiter=boom)
        assert verdict.outcome == "NEEDS EVIDENCE"


def test_reproducibility_hash_stable():
    with tempfile.TemporaryDirectory() as tmp:
        store = setup_case(tmp)
        fake = lambda s: {"outcome": "ACCEPTED", "confidence": 0.8,
                          "uncertainty": "u", "reasoning": ["r"],
                          "_model": "fake", "_usage": {}}
        v1 = arbiter_service.decide(store, "TEST-3", arbiter=fake,
                                    at="2026-12-25T02:00:00+07:00")
        v2 = arbiter_service.decide(store, "TEST-3", arbiter=fake,
                                    at="2026-12-25T03:00:00+07:00")
        assert v1.reproducibility_hash() == v2.reproducibility_hash()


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
