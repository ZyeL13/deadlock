"""Reproducible verification runner.

Closes the authenticity gap for test reports: instead of trusting a
submitted report's numbers, re-execute the declared test command and
compare the fresh result against the claimed report. A fabricated but
internally consistent report passes consistency checks; it does not
survive re-execution.

Safety: commands run without a shell, with a timeout, and only when
the caller explicitly supplies the command (never taken from evidence
content, which is attacker-controlled). Output is hashed and recorded.
"""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
from datetime import datetime, timezone

from .store import CaseStore

_COUNT_RE = re.compile(r"(\d+)\s*/\s*(\d+)\s+tests passed")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def rerun_tests(store: CaseStore, case_id: str, command: list[str],
                cwd: str | None = None, timeout: int = 300) -> dict:
    if not command or not all(isinstance(c, str) for c in command):
        raise ValueError("command must be a non-empty list of strings")
    proc = subprocess.run(command, cwd=cwd, capture_output=True,
                          text=True, timeout=timeout)
    output = proc.stdout + proc.stderr
    # Dedupe identical count lines: echoing a result line must not
    # double-count it.
    seen = dict.fromkeys(_COUNT_RE.findall(output))
    fresh = [{"passed": int(a), "total": int(b)} for a, b in seen]
    fresh_total = sum(f["total"] for f in fresh)
    fresh_passed = sum(f["passed"] for f in fresh)

    claimed = None
    for record in store.evidence_records(case_id):
        if record.type == "test_report":
            try:
                claimed = json.loads(
                    store.evidence_blob(case_id, record.id).decode())
            except (ValueError, UnicodeDecodeError):
                claimed = None
    matches_claim = bool(
        proc.returncode == 0 and claimed and fresh_total > 0
        and claimed.get("total") == fresh_total
        and claimed.get("passed") == fresh_passed
        and claimed.get("failed") == fresh_total - fresh_passed)
    result = {
        "case_id": case_id,
        "command": command,
        "exit_code": proc.returncode,
        "fresh_counts": fresh,
        "fresh_total": fresh_total,
        "fresh_passed": fresh_passed,
        "claimed_report": claimed,
        "matches_claim": matches_claim,
        "output_sha256": hashlib.sha256(output.encode()).hexdigest(),
        "ran_at": _now(),
    }
    store.save_json(case_id, "rerun.json", result)
    store.append_audit(case_id, "verification_rerun",
                       {"command": command, "exit_code": proc.returncode,
                        "fresh_total": fresh_total,
                        "fresh_passed": fresh_passed,
                        "matches_claim": matches_claim,
                        "output_sha256": result["output_sha256"]})
    return result
