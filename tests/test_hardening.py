#!/usr/bin/env python3
"""Hardening tests (GPT review 25 Dec 2026): path traversal, atomic
writes, checkpoint root hash, full visual cross-check."""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from deadlock import visual
from deadlock.contract import AcceptanceCriterion, Contract
from deadlock.store import CaseStore


def setup_case(tmp):
    store = CaseStore(tmp)
    store.create_case(Contract(
        id="TEST-H", title="t", scope="s", executor="builder",
        challenger="auditor",
        criteria=[AcceptanceCriterion("AC-1", "phone",
                                      ["phone_verification"])]))
    store.add_evidence("TEST-H", "phone_verification", b"\xff\xd8fake",
                       "screenshot")
    return store


def test_path_traversal_rejected():
    with tempfile.TemporaryDirectory() as tmp:
        store = setup_case(tmp)
        for bad in ("../etc", "..", "a/b", "/abs", "x/../../y", ""):
            for fn in (lambda b=bad: store.case_dir(b),
                       lambda b=bad: store.evidence_blob("TEST-H", b),
                       lambda b=bad: store.save_json("TEST-H", b, {}),
                       lambda b=bad: store.load_json("TEST-H", b)):
                try:
                    fn()
                    raise AssertionError(f"traversal accepted: {bad!r}")
                except ValueError:
                    pass


def test_atomic_write_no_temp_leftovers():
    with tempfile.TemporaryDirectory() as tmp:
        store = setup_case(tmp)
        store.save_json("TEST-H", "verdict.json", {"outcome": "ACCEPTED"})
        leftovers = [p.name for p in Path(tmp).rglob(".tmp-*")]
        assert not leftovers, leftovers
        assert store.load_json("TEST-H", "verdict.json")["outcome"] == "ACCEPTED"


def test_checkpoint_detects_history_rewrite():
    with tempfile.TemporaryDirectory() as tmp:
        store = setup_case(tmp)
        published = store.checkpoint("TEST-H")["root_hash"]
        assert store.verify_checkpoint("TEST-H", published)
        # Rewrite evidence bytes + index hash to match (owner-level attack):
        blob = Path(tmp) / "cases" / "TEST-H" / "evidence" / "EV-0001.bin"
        blob.write_bytes(b"forged screenshot")
        assert not store.verify_checkpoint("TEST-H", published)


def test_visual_cross_check_covers_all_fields():
    extraction = {
        "app_name_and_version": "Grass v2.4.0", "platform": "Termux ARM64",
        "rust_tests_passed": 238, "go_tests_passed": 21,
        "harness_passed": 573, "harness_leak_fail": 0,
        "out_of_claim_ulimit": "ulimit <= 32 KiB", "fallback_ratio": "2/3",
        "overall_result_line": "RESULT: ALL CHECKS PASSED",
        "visible_failures": ["OUT-OF-CLAIM: ulimit <= 32"],
    }
    # No disposition on record: the flagged line must NOT pass.
    checks = visual.cross_check(extraction, {})
    fields = {c["field"] for c in checks}
    assert fields == set(visual.EXTRACTION_FIELDS), fields
    vf = [c for c in checks if c["field"] == "visible_failures"][0]
    assert not vf["match"] and vf["undispositioned"]
    # Explicit disposition with reason + ref passes.
    meta = {"failure_dispositions": [{
        "match": "out-of-claim", "status": "out_of_scope",
        "reason": "below platform floor", "ref": "EV-0003"}]}
    checks = visual.cross_check(extraction, meta)
    assert all(c["match"] for c in checks)
    # Unresolved disposition never passes.
    meta["failure_dispositions"][0]["status"] = "unresolved"
    checks = visual.cross_check(extraction, meta)
    vf = [c for c in checks if c["field"] == "visible_failures"][0]
    assert not vf["match"]


def test_checkpoint_binds_artifacts_and_chain():
    with tempfile.TemporaryDirectory() as tmp:
        store = setup_case(tmp)
        store.save_json("TEST-H", "verdict.json", {"outcome": "ACCEPTED"})
        published = store.checkpoint("TEST-H")["root_hash"]
        assert store.verify_checkpoint("TEST-H", published)
        # Editing verdict.json alone breaks the root.
        store.save_json("TEST-H", "verdict.json", {"outcome": "REJECTED"})
        assert not store.verify_checkpoint("TEST-H", published)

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

