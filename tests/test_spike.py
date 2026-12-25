"""Spike tests: run with `python3 -m pytest tests/ -q` or plain python3."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from deadlock.arbiter import TokenFactoryArbiter
from deadlock.audit import AuditTrail
from deadlock.dispute import Dispute
from deadlock.evidence import EvidenceVault
from spike.run_spike import run_case


def test_clean_case_accepted_with_arbiter():
    verdict, audit = run_case("clean")
    assert verdict.outcome == "ACCEPTED"
    assert verdict.ai_analysis is not None
    assert all(c["passed"] for c in verdict.deterministic_checks)
    assert audit.verify_chain()


def test_tampered_evidence_needs_evidence_and_skips_arbiter():
    verdict, _ = run_case("tampered")
    assert verdict.outcome == "NEEDS EVIDENCE"
    assert verdict.ai_analysis is None  # arbiter cannot override integrity failure
    assert any("INTEGRITY FAILURE" in c["detail"]
               for c in verdict.deterministic_checks if not c["passed"])


def test_missing_evidence_needs_evidence():
    verdict, _ = run_case("missing")
    assert verdict.outcome == "NEEDS EVIDENCE"
    assert verdict.ai_analysis is None


def test_reproducible_verdict():
    a, _ = run_case("clean")
    b, _ = run_case("clean")
    assert a.reproducibility_hash() == b.reproducibility_hash()


def test_unreferenced_objection_rejected():
    dispute = Dispute(contract_id="X", executor_claims=[])
    try:
        dispute.raise_objection("Challenger", "trust me", [], {"EV-0001"})
        raise AssertionError("unreferenced objection was admitted")
    except ValueError:
        pass


def test_audit_chain_detects_edit():
    trail = AuditTrail()
    trail.append("a", {"n": 1})
    trail.append("b", {"n": 2})
    assert trail.verify_chain()
    trail.entries[0]["payload"]["n"] = 99
    assert not trail.verify_chain()


def test_vault_detects_tamper():
    vault = EvidenceVault()
    record = vault.add("logs", b"original", "test")
    assert vault.verify_integrity(record.id)
    vault.tamper_for_test(record.id, b"altered!")
    assert not vault.verify_integrity(record.id)


def test_grass_real_case_needs_phone_evidence():
    from pathlib import Path
    if not (Path.home() / 'workspace/grass').exists():
        raise SkipTest('requires builder Grass workspace; flagship case data ships in data/')
    from spike.case_grass import run_grass_case
    verdict, audit = run_grass_case()
    assert verdict.outcome == "NEEDS EVIDENCE"
    assert verdict.ai_analysis is None
    failed = [c for c in verdict.deterministic_checks if not c["passed"]]
    assert len(failed) == 1
    assert "phone_verification" in failed[0]["name"]
    assert audit.verify_chain()


def test_phone_gate_capture_refuses_incomplete_output():
    import tempfile
    from pathlib import Path as _P
    from spike.phone_gate import capture, missing_markers
    assert missing_markers("banner v2.4.0 only")
    with tempfile.TemporaryDirectory() as tmp:
        dest = _P(tmp) / "phone.txt"
        try:
            capture(b"banner v2.4.0, Rust 238", dest)
            raise AssertionError("incomplete output was captured")
        except ValueError:
            pass
        assert not dest.exists()


def test_phone_gate_capture_accepts_complete_output_verbatim():
    import hashlib
    import tempfile
    from pathlib import Path as _P
    from spike.phone_gate import capture
    # Synthetic fixture for the validator only — never real evidence.
    raw = (b"Grass v2.4.0\nRust 238 Go 21\nharness 573/573 rss\n"
           b"OUT-OF-CLAIM at 32 KiB\nfallback asserted 2/3\n")
    with tempfile.TemporaryDirectory() as tmp:
        dest = _P(tmp) / "phone.txt"
        digest = capture(raw, dest)
        assert dest.read_bytes() == raw
        assert digest == hashlib.sha256(raw).hexdigest()


def test_grass_round2_accepted_with_warnings():
    from pathlib import Path
    if not (Path.home() / 'workspace/grass').exists():
        raise SkipTest('requires builder Grass workspace; flagship case data ships in data/')
    from spike.case_grass import run_grass_case_round2
    verdict, audit = run_grass_case_round2()
    assert verdict.outcome == "ACCEPTED"
    assert verdict.ai_analysis is not None
    assert all(c["passed"] for c in verdict.deterministic_checks)
    assert verdict.confidence < 0.8  # MEDIUMs dispositioned, not yet fixed
    assert audit.verify_chain()


def test_token_factory_arbiter_requires_key():
    arbiter = TokenFactoryArbiter(api_key="")
    try:
        arbiter.analyze({})
        raise AssertionError("arbiter ran without a key")
    except RuntimeError:
        pass


class SkipTest(Exception):
    pass


if __name__ == "__main__":
    tests = [(k, v) for k, v in sorted(globals().items())
             if k.startswith("test_")]
    passed = skipped = failed = 0
    for name, test in tests:
        try:
            test()
            passed += 1
            print(f"PASS {name}")
        except SkipTest as e:
            skipped += 1
            print(f"SKIP {name}: {e}")
        except Exception as e:
            failed += 1
            print(f"FAIL {name}: {e}")
    print(f"\n{passed}/{len(tests)} tests passed"
          + (f" ({skipped} skipped)" if skipped else ""))
    raise SystemExit(1 if failed else 0)
