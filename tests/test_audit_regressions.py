#!/usr/bin/env python3
"""Regression tests for the independent audit (25 Dec 2026, REJECT
48/100): H1 relabel, H2 vacuous, H3 fail-open, H4 lost appends,
H5 visual void, plus runner/type/finality probes."""
import json
import sys
import tempfile
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from deadlock import arbiter_service, protocol, runner, visual
from deadlock.api import DeadlockClient
from deadlock.contract import AcceptanceCriterion, Contract
from deadlock.store import CaseStore

RUBBER = lambda s: {"outcome": "ACCEPTED", "confidence": 0.99,
                    "uncertainty": "none", "reasoning": ["ok"],
                    "_model": "rubber", "_usage": {}}


def make_case(tmp, case_id="AUD"):
    store = CaseStore(tmp)
    store.create_case(Contract(
        id=case_id, title="t", scope="s", executor="builder",
        challenger="auditor",
        criteria=[AcceptanceCriterion("AC-1", "phone",
                                      ["phone_verification"])]))
    protocol.open_dispute(store, case_id, ["done"])
    return store


def test_h1_relabel_detected_and_root_moves():
    with tempfile.TemporaryDirectory() as tmp:
        store = make_case(tmp)
        store.add_evidence("AUD", "marketing_image", b"banner", "design")
        root_before = store.checkpoint("AUD")["root_hash"]
        index_path = Path(tmp) / "cases/AUD/evidence/index.json"
        index = json.loads(index_path.read_text())
        index[0]["type"] = "phone_verification"
        index_path.write_text(json.dumps(index))
        verdict = arbiter_service.decide(store, "AUD", arbiter=RUBBER)
        assert verdict.outcome == "NEEDS EVIDENCE"
        assert store.checkpoint("AUD")["root_hash"] != root_before
        assert not store.verify_checkpoint("AUD", root_before)


def test_h2_vacuous_contract_refused():
    with tempfile.TemporaryDirectory() as tmp:
        store = make_case(tmp)
        forged = Contract(id="AUD", title="t", scope="s",
                          executor="same", challenger="same", criteria=[])
        path = Path(tmp) / "cases/AUD/contract.json"
        path.write_text(json.dumps(forged.to_dict()))
        try:
            arbiter_service.decide(store, "AUD", arbiter=RUBBER)
            raise AssertionError("vacuous contract accepted")
        except ValueError:
            pass


def test_h3_identity_fails_closed():
    with tempfile.TemporaryDirectory() as tmp:
        admin = DeadlockClient(root=tmp)
        admin.register_actor("builder", "b-secret")
        admin.register_actor("auditor", "a-secret")
        builder = DeadlockClient(root=tmp, actor="builder",
                                 secret="b-secret")
        builder.create_contract(
            "AUD", "t", "s", "builder", "auditor",
            [{"id": "AC-1", "description": "phone",
              "required_evidence": ["phone_verification"]}])
        builder.raise_dispute("AUD", ["done"])
        anon = DeadlockClient(root=tmp)
        impostor = DeadlockClient(root=tmp, actor="builder")
        for client, fn in (
                (anon, lambda c: c.advance_round("AUD")),
                (impostor, lambda c: c.submit_evidence(
                    "AUD", "phone_verification", b"x", "phone"))):
            try:
                fn(client)
                raise AssertionError("fail-open identity admitted")
            except PermissionError:
                pass


def test_h4_concurrent_appends_lose_nothing():
    with tempfile.TemporaryDirectory() as tmp:
        store = make_case(tmp)
        before = len(store.load_audit("AUD").entries)
        def append(n):
            CaseStore(tmp).append_audit("AUD", "probe", {"n": n})
        threads = [threading.Thread(target=append, args=(n,))
                   for n in range(16)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        audit = store.load_audit("AUD")
        assert len(audit.entries) == before + 16
        assert audit.verify_chain()


def test_h5_visual_mismatch_blocks_verdict():
    with tempfile.TemporaryDirectory() as tmp:
        store = make_case(tmp)
        store.add_evidence("AUD", "phone_verification", b"shot", "phone")
        store.save_json("AUD", "visual_inspection.json", {
            "evidence_id": "EV-0001", "all_markers_match": False})
        verdict = arbiter_service.decide(store, "AUD", arbiter=RUBBER)
        assert verdict.outcome == "NEEDS EVIDENCE"
        # Empty-match disposition never waves a failure through.
        extraction = {"visible_failures": ["FATAL: everything broken"]}
        checks = visual.cross_check(extraction, {
            "_evidence_ids": ["EV-0001"],
            "failure_dispositions": [{
                "match": "", "status": "accepted_risk",
                "reason": "x", "ref": "EV-9999"}]})
        vf = [c for c in checks if c["field"] == "visible_failures"][0]
        assert not vf["match"]


def test_runner_exit_code_and_echo():
    with tempfile.TemporaryDirectory() as tmp:
        store = CaseStore(tmp)
        store.create_case(Contract(
            id="AUD", title="t", scope="s", executor="builder",
            challenger="auditor",
            criteria=[AcceptanceCriterion("AC-1", "tests",
                                          ["test_report"])]))
        store.add_evidence("AUD", "test_report", json.dumps(
            {"total": 4, "passed": 4, "failed": 0}).encode(), "ci")
        result = runner.rerun_tests(store, "AUD", [
            sys.executable, "-c",
            "print('4/4 tests passed'); print('4/4 tests passed'); "
            "raise SystemExit(1)"])
        assert not result["matches_claim"]


def test_decide_requires_dispute_and_finality():
    with tempfile.TemporaryDirectory() as tmp:
        store = CaseStore(tmp)
        store.create_case(Contract(
            id="AUD", title="t", scope="s", executor="builder",
            challenger="auditor",
            criteria=[AcceptanceCriterion("AC-1", "phone",
                                          ["phone_verification"])]))
        store.add_evidence("AUD", "phone_verification", b"shot", "phone")
        try:
            arbiter_service.decide(store, "AUD", arbiter=RUBBER)
            raise AssertionError("verdict without dispute")
        except ValueError:
            pass
        protocol.open_dispute(store, "AUD", ["done"])
        calls = []
        counting = lambda s: calls.append(1) or RUBBER(s)
        v1 = arbiter_service.decide(store, "AUD", arbiter=counting)
        v2 = arbiter_service.decide(store, "AUD", arbiter=counting)
        assert v1.outcome == v2.outcome == "ACCEPTED"
        assert len(calls) == 1  # finality: no re-roll on same state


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
