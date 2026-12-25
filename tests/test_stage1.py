#!/usr/bin/env python3
"""Stage 1 tests: persistent contract engine + evidence vault."""
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from deadlock.contract import AcceptanceCriterion, Contract
from deadlock.store import CaseStore, validate_contract


def make_contract(cid="TEST-1", executor="builder", challenger="auditor"):
    return Contract(
        id=cid, title="Test case", scope="scope", executor=executor,
        challenger=challenger,
        criteria=[AcceptanceCriterion("AC-1", "tests pass", ["test_report"])])


def test_create_and_reload():
    with tempfile.TemporaryDirectory() as tmp:
        store = CaseStore(tmp)
        store.create_case(make_contract())
        loaded = store.load_contract("TEST-1")
        assert loaded.title == "Test case" and loaded.version == 1
        assert store.list_cases() == ["TEST-1"]


def test_validation_rejects_same_party():
    errors = validate_contract(make_contract(executor="same",
                                             challenger="same"))
    assert any("independence" in e for e in errors)


def test_evidence_persist_dedup_and_verify():
    with tempfile.TemporaryDirectory() as tmp:
        store = CaseStore(tmp)
        store.create_case(make_contract())
        r1 = store.add_evidence("TEST-1", "test_report", b"259 passed",
                                "unit test")
        r2 = store.add_evidence("TEST-1", "test_report", b"259 passed",
                                "unit test again")
        assert r1.id == r2.id  # dedup by hash+type
        results = store.verify_evidence("TEST-1")
        assert len(results) == 1 and results[0]["ok"]
        # reload from disk in a fresh store instance
        assert CaseStore(tmp).verify_evidence("TEST-1")[0]["ok"]


def test_tampered_artifact_detected():
    with tempfile.TemporaryDirectory() as tmp:
        store = CaseStore(tmp)
        store.create_case(make_contract())
        r = store.add_evidence("TEST-1", "test_report", b"259 passed", "t")
        blob = Path(tmp) / "cases" / "TEST-1" / "evidence" / f"{r.id}.bin"
        blob.write_bytes(b"999 passed")  # alter after capture
        results = store.verify_evidence("TEST-1")
        assert not results[0]["ok"] and "MISMATCH" in results[0]["detail"]


def test_altered_contract_detected():
    with tempfile.TemporaryDirectory() as tmp:
        store = CaseStore(tmp)
        store.create_case(make_contract())
        p = Path(tmp) / "cases" / "TEST-1" / "contract.json"
        data = json.loads(p.read_text())
        data["title"] = "quietly changed"
        p.write_text(json.dumps(data))
        try:
            store.load_contract("TEST-1")
            raise AssertionError("altered contract not detected")
        except ValueError as e:
            assert "hash mismatch" in str(e)


def test_amend_versions_and_audit():
    with tempfile.TemporaryDirectory() as tmp:
        store = CaseStore(tmp)
        store.create_case(make_contract())
        updated = make_contract()
        updated.scope = "wider scope"
        amended = store.amend_contract("TEST-1", updated, "scope clarified")
        assert amended.version == 2
        assert (Path(tmp) / "cases" / "TEST-1"
                / "contract.v1.json").exists()
        audit = store.load_audit("TEST-1")
        assert audit.verify_chain()
        events = [e["event"] for e in audit.entries]
        assert events == ["contract_created", "contract_amended"]


def test_audit_history_edit_detected():
    with tempfile.TemporaryDirectory() as tmp:
        store = CaseStore(tmp)
        store.create_case(make_contract())
        store.add_evidence("TEST-1", "test_report", b"x", "t")
        p = Path(tmp) / "cases" / "TEST-1" / "audit.jsonl"
        lines = p.read_text().splitlines()
        entry = json.loads(lines[0])
        entry["payload"]["title"] = "rewritten history"
        lines[0] = json.dumps(entry, sort_keys=True)
        p.write_text("\n".join(lines) + "\n")
        assert not store.load_audit("TEST-1").verify_chain()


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
