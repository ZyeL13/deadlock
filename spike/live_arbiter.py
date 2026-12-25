#!/usr/bin/env python3
"""Live Token Factory arbiter call on the Grass round-2 case.
Replaces the labelled mock with real Nemotron inference via the
custom.nebius-tokenfactory connector (key stays in Secure Vault).
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from spike.case_grass import (AUDIT_FILE, AUDITOR_OBJECTION_R2,
                              BUILDER_CLAIMS, PHONE_SCREENSHOT,
                              ROUND2_TIME, build_contract, build_vault)
from deadlock.verify import run_all_checks

HELPER = Path.home() / ("workspace/custom-connectors/"
                        "custom.nebius-tokenfactory/bin/nebius_tf.py")

contract = build_contract()
vault = build_vault()
vault.add("phone_verification", PHONE_SCREENSHOT.read_bytes(),
          source="zyel Termux screenshot 2026-12-21 00:18 WIB",
          metadata={"markers": ["v2.4.0", "Rust 238", "Go 21",
                                "harness 573", "OUT-OF-CLAIM 32 KiB",
                                "fallback 2/3"]},
          captured_at=ROUND2_TIME)
vault.add("audit_report", AUDIT_FILE.read_bytes(),
          source="external auditor report (Grass v2.4.0)",
          metadata={"verdict": "PASS WITH WARNINGS", "high": 0, "medium": 2},
          captured_at=ROUND2_TIME)
checks = run_all_checks(contract, vault, BUILDER_CLAIMS)

case_summary = {
    "contract": contract.to_dict(),
    "executor_claims": BUILDER_CLAIMS,
    "challenger_objection": AUDITOR_OBJECTION_R2,
    "evidence_captured": [
        {"type": r.type, "sha256": r.sha256[:16], "source": r.source,
         "metadata": r.metadata} for r in vault.all_records()],
    "deterministic_checks": [
        {"name": c.name, "passed": c.passed, "detail": c.detail}
        for c in checks],
    "note": ("Round 1 of this case returned NEEDS EVIDENCE because the "
             "phone_verification evidence was absent. Round 2 adds the "
             "phone gate screenshot and the external audit report "
             "(PASS WITH WARNINGS, 0 HIGH, 2 MEDIUM file findings, fix "
             "authorized as v2.4.1 but not yet applied)."),
}

system = (
    "You are the arbiter in DEADLOCK, a trust and dispute resolution "
    "system for autonomous AI agents. Rules: evidence over claims; "
    "deterministic verification results are authoritative and cannot be "
    "overridden; if evidence is insufficient the outcome must be "
    "NEEDS EVIDENCE; never invent facts not present in the case; "
    "residual risks must be stated, not hidden. Outcomes are exactly "
    "ACCEPTED, REJECTED, or NEEDS EVIDENCE. Respond with JSON only: "
    '{"outcome": "...", "confidence": 0.0-1.0, "uncertainty": "...", '
    '"reasoning": ["...", "..."]}'
)

body = {
    "model": "nvidia/Nemotron-3.5-Super-VL",
    "temperature": 0,
    "response_format": {"type": "json_object"},
    "messages": [
        {"role": "system", "content": system},
        {"role": "user", "content": "Case:\n" + json.dumps(case_summary, indent=2)},
    ],
}

with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
    json.dump(body, f)
    body_path = f.name

out = subprocess.run([sys.executable, str(HELPER), "chat", body_path],
                     capture_output=True, text=True, timeout=180)
if out.returncode != 0:
    print("CALL FAILED:", out.stderr[:1000] or out.stdout[:1000])
    raise SystemExit(1)

resp = json.loads(out.stdout)
content = resp["choices"][0]["message"]["content"]
usage = resp.get("usage", {})
print("model:", resp.get("model"))
print("usage:", usage)
print("arbiter JSON:")
print(content)

result = {"model": resp.get("model"), "usage": usage,
          "arbiter": json.loads(content)}
Path(__file__).with_name("verdict-grass-live.json").write_text(
    json.dumps(result, indent=2))
print("written spike/verdict-grass-live.json")
