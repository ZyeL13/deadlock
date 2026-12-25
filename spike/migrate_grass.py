#!/usr/bin/env python3
"""Migrate the Grass flagship case into the persistent Stage 1 store.
Idempotent: re-running dedups evidence by hash+type.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from deadlock.store import CaseStore
from spike.case_grass import (AUDIT_FILE, AUDITOR_OBJECTION,
                              AUDITOR_OBJECTION_R2, BUILDER_CLAIMS,
                              PHONE_SCREENSHOT, ROUND2_TIME, build_contract,
                              build_vault)

store = CaseStore()
contract = build_contract()
if contract.id not in store.list_cases():
    store.create_case(contract, at="2026-12-21T00:05:00+07:00")
    print(f"created case {contract.id}")
else:
    print(f"case {contract.id} exists")

vault = build_vault()
for record in vault.all_records():
    saved = store.add_evidence(
        contract.id, record.type, vault.blob(record.id), record.source,
        record.metadata, captured_at=record.captured_at)
    print(f"  {saved.id} {saved.type} sha256:{saved.sha256[:16]}")

phone = store.add_evidence_file(
    contract.id, "phone_verification", PHONE_SCREENSHOT,
    "zyel Termux screenshot 2026-12-21 00:18 WIB",
    {"markers": ["v2.4.0", "Rust 238", "Go 21", "harness 573",
                 "OUT-OF-CLAIM 32 KiB", "fallback 2/3"]},
    captured_at=ROUND2_TIME)
print(f"  {phone.id} phone_verification sha256:{phone.sha256[:16]}")

ext = store.add_evidence_file(
    contract.id, "audit_report", AUDIT_FILE,
    "external auditor report (Grass v2.4.0)",
    {"verdict": "PASS WITH WARNINGS", "high": 0, "medium": 2},
    captured_at=ROUND2_TIME)
print(f"  {ext.id} audit_report (external) sha256:{ext.sha256[:16]}")

store.save_json(contract.id, "dispute.json", {
    "executor_claims": BUILDER_CLAIMS,
    "objections": [
        {"round": 1, "by": contract.challenger,
         "statement": AUDITOR_OBJECTION},
        {"round": 2, "by": contract.challenger,
         "statement": AUDITOR_OBJECTION_R2},
    ],
})

live = json.loads((Path(__file__).parent / "verdict-grass-live.json")
                  .read_text())
store.save_json(contract.id, "verdict.json", {
    "outcome": live["arbiter"]["outcome"],
    "confidence": live["arbiter"]["confidence"],
    "uncertainty": live["arbiter"]["uncertainty"],
    "reasoning": live["arbiter"]["reasoning"],
    "arbiter_model": live["model"],
    "arbiter_usage": live["usage"],
    "decided_at": "2026-12-22T13:15:00+07:00",
})
store.append_audit(contract.id, "verdict_recorded",
                   {"outcome": live["arbiter"]["outcome"],
                    "confidence": live["arbiter"]["confidence"],
                    "arbiter_model": live["model"]},
                   at="2026-12-22T13:15:00+07:00")
print("dispute + live verdict recorded")
