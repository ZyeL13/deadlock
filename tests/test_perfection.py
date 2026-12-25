#!/usr/bin/env python3
"""Perfection round tests: rerun runner, locking, actor identity."""
import json
import sys
import tempfile
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from deadlock import runner
from deadlock.api import DeadlockClient
from deadlock.contract import AcceptanceCriterion, Contract
from deadlock.store import CaseStore

ROOT = Path(__file__).resolve().parent.parent


def make_case(tmp, claimed_total=3):
    store = CaseStore(tmp)
    store.create_case(Contract(
        id="PERF", title="t", scope="s", executor="builder",
        challenger="auditor",
        criteria=[AcceptanceCriterion("AC-1", "tests", ["test_report"])]))
    store.add_evidence("PERF", "test_report", json.dumps(
        {"total": claimed_total, "passed": claimed_total,
         "failed": 0}).encode(), "ci")
    return store


def test_rerun_catches_fabricated_report():
    with tempfile.TemporaryDirectory() as tmp:
        # Claim 999 tests; the real suite file has far fewer.
        store = make_case(tmp, claimed_total=999)
        result = runner.rerun_tests(
            store, "PERF",
            [sys.executable, "tests/test_api.py"], cwd=str(ROOT))
        assert result["fresh_total"] > 0
        assert not result["matches_claim"]
        assert store.load_json("PERF", "rerun.json")


def test_rerun_confirms_honest_report():
    with tempfile.TemporaryDirectory() as tmp:
        store = make_case(tmp, claimed_total=4)
        result = runner.rerun_tests(
            store, "PERF",
            [sys.executable, "tests/test_api.py"], cwd=str(ROOT))
        assert result["matches_claim"], result


def test_concurrent_evidence_unique_ids():
    with tempfile.TemporaryDirectory() as tmp:
        store = make_case(tmp)
        def add(n):
            CaseStore(tmp).add_evidence(
                "PERF", "note", f"artifact-{n}".encode(), "thread")
        threads = [threading.Thread(target=add, args=(n,))
                   for n in range(12)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        ids = [r.id for r in store.evidence_records("PERF")]
        assert len(ids) == len(set(ids)) == 13, ids
        assert all(r["ok"] for r in store.verify_evidence("PERF"))


def test_registered_actor_needs_secret():
    with tempfile.TemporaryDirectory() as tmp:
        admin = DeadlockClient(root=tmp)
        admin.register_actor("builder", "s3cret")
        admin.register_actor("auditor", "aud-secret")
        DeadlockClient(root=tmp, actor="builder",
                       secret="s3cret").create_contract(
            "PERF", "t", "s", "builder", "auditor",
            [{"id": "AC-1", "description": "tests",
              "required_evidence": ["test_report"]}])
        impostor = DeadlockClient(root=tmp, actor="builder",
                                  secret="wrong")
        try:
            impostor.submit_evidence("PERF", "test_report", b"{}", "x")
            raise AssertionError("impostor admitted")
        except PermissionError:
            pass
        real = DeadlockClient(root=tmp, actor="builder", secret="s3cret")
        real.submit_evidence("PERF", "test_report",
                             json.dumps({"total": 1, "passed": 1,
                                         "failed": 0}).encode(), "ci")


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
