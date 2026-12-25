"""Stage 4: Nemotron Visual Inspector integrated with the protocol.

Gate: image analysis terbukti — visual extraction is schema-validated,
cross-checked deterministically against the evidence record's claimed
markers, and recorded with an audit entry. The inspector extracts; it
never decides acceptance. A mismatch between what the image shows and
what the evidence record claims is a flag for the arbiter, surfaced
explicitly, never silently reconciled.
"""
from __future__ import annotations

import base64
import json
import subprocess
import sys
import tempfile
from datetime import datetime, timezone

from .arbiter_service import MODEL, chat_completion
from .store import CaseStore

EXTRACTION_FIELDS = (
    "app_name_and_version", "platform", "rust_tests_passed",
    "go_tests_passed", "harness_passed", "harness_leak_fail",
    "out_of_claim_ulimit", "fallback_ratio", "overall_result_line",
    "visible_failures",
)

SYSTEM_PROMPT = (
    "You are the visual evidence inspector in DEADLOCK. Extract only "
    "what is visibly present in the image. Never invent values. If a "
    "field is not readable, say null. Respond with JSON only."
)

USER_PROMPT = (
    "This screenshot is claimed to be a Grass v2.4.0 phone gate run on "
    "Android/Termux. Extract: app_name_and_version, platform, "
    "rust_tests_passed, go_tests_passed, harness_passed, "
    "harness_leak_fail, out_of_claim_ulimit, fallback_ratio, "
    "overall_result_line. Also list any visible failure or error lines "
    "in visible_failures (empty list if none). JSON keys exactly as named."
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def validate_extraction(raw) -> tuple[dict | None, list[str]]:
    if not isinstance(raw, dict):
        return None, ["extraction is not a JSON object"]
    errors = [f"missing field {f}" for f in EXTRACTION_FIELDS if f not in raw]
    if "visible_failures" in raw and not isinstance(
            raw["visible_failures"], list):
        errors.append("visible_failures must be a list")
    return (None, errors) if errors else (raw, [])


def cross_check(extraction: dict, metadata: dict) -> list[dict]:
    """Deterministic marker comparison: claimed vs seen."""
    checks = []
    expected = {
        "rust_tests_passed": 238, "go_tests_passed": 21,
        "harness_passed": 573, "harness_leak_fail": 0,
    }
    for field, want in expected.items():
        got = extraction.get(field)
        checks.append({"field": field, "expected": want, "seen": got,
                       "match": got == want})
    version = str(extraction.get("app_name_and_version") or "")
    checks.append({"field": "app_name_and_version",
                   "expected": "contains v2.4.0", "seen": version,
                   "match": "v2.4.0" in version})
    overall = str(extraction.get("overall_result_line") or "")
    checks.append({"field": "overall_result_line",
                   "expected": "contains ALL CHECKS PASSED", "seen": overall,
                   "match": "ALL CHECKS PASSED" in overall})
    platform = str(extraction.get("platform") or "")
    checks.append({"field": "platform", "expected": "Termux / ARM64",
                   "seen": platform,
                   "match": "termux" in platform.lower()
                   and "arm64" in platform.lower()})
    fallback = str(extraction.get("fallback_ratio") or "")
    checks.append({"field": "fallback_ratio", "expected": "2/3",
                   "seen": fallback, "match": "2/3" in fallback})
    ulimit = str(extraction.get("out_of_claim_ulimit") or "")
    checks.append({"field": "out_of_claim_ulimit",
                   "expected": "mentions 32 KiB floor", "seen": ulimit,
                   "match": "32" in ulimit})
    # visible_failures: no substring whitelist. Every flagged line needs
    # an explicit disposition in the case record (metadata
    # "failure_dispositions": [{"match": "...", "status":
    # "accepted_risk"|"out_of_scope"|"unresolved", "reason": "...",
    # "ref": "EV-...."}]). Only accepted_risk/out_of_scope with a reason
    # and an evidence ref pass; anything else is a mismatch. A system
    # that waves through its own known failures contradicts its purpose.
    dispositions = metadata.get("failure_dispositions") or []
    failures = extraction.get("visible_failures") or []
    undispositioned = []
    for failure in failures:
        text = str(failure).lower()
        known_refs = set(metadata.get("_evidence_ids") or [])
        ok = any(
            str(d.get("match", "")).strip()
            and str(d.get("match", "")).lower() in text
            and d.get("status") in ("accepted_risk", "out_of_scope")
            and str(d.get("reason", "")).strip()
            and str(d.get("ref", "")).strip()
            and (not known_refs or d.get("ref") in known_refs)
            for d in dispositions)
        if not ok:
            undispositioned.append(failure)
    checks.append({"field": "visible_failures",
                   "expected": "every flagged line has an explicit "
                               "accepted_risk/out_of_scope disposition "
                               "with reason and evidence ref",
                   "seen": failures, "match": not undispositioned,
                   "undispositioned": undispositioned})
    return checks


def token_factory_inspector(image_bytes: bytes) -> dict:
    img_b64 = base64.b64encode(image_bytes).decode()
    body = {
        "model": MODEL,
        "temperature": 0,
        "max_tokens": 16000,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": [
                {"type": "text", "text": USER_PROMPT},
                {"type": "image_url",
                 "image_url": {"url": f"data:image/jpeg;base64,{img_b64}"}},
            ]},
        ],
    }
    resp = chat_completion(body)
    choice = resp["choices"][0]
    if choice.get("finish_reason") == "length":
        raise RuntimeError("visual output truncated (finish_reason=length)")
    parsed = json.loads(choice["message"]["content"])
    parsed["_model"] = resp.get("model")
    parsed["_usage"] = resp.get("usage", {})
    return parsed


def inspect_evidence(store: CaseStore, case_id: str, evidence_id: str,
                     inspector=token_factory_inspector,
                     at: str | None = None) -> dict:
    records = {r.id: r for r in store.evidence_records(case_id)}
    record = records.get(evidence_id)
    if record is None:
        raise FileNotFoundError(f"evidence {evidence_id} not in {case_id}")
    # Integrity first: never inspect altered bytes as if they were captured.
    integrity = {r["id"]: r["ok"] for r in store.verify_evidence(case_id)}
    if not integrity.get(evidence_id):
        raise ValueError(f"evidence {evidence_id} integrity check failed; "
                         "refusing visual inspection of altered bytes")
    raw = inspector(store.evidence_blob(case_id, evidence_id))
    extraction, errors = validate_extraction(raw)
    result = {
        "case_id": case_id,
        "evidence_id": evidence_id,
        "evidence_sha256": record.sha256,
        "inspected_at": at or _now(),
        "model": raw.get("_model", MODEL) if isinstance(raw, dict) else MODEL,
        "usage": raw.get("_usage", {}) if isinstance(raw, dict) else {},
        "extraction": extraction,
        "schema_errors": errors,
        "cross_checks": cross_check(
            extraction,
            {**record.metadata,
             "_evidence_ids": [r.id for r in store.evidence_records(case_id)],
             **({"failure_dispositions":
                 (store.load_json(case_id, "notes.json") or {})
                 .get("failure_dispositions")}
                if (store.load_json(case_id, "notes.json") or {})
                .get("failure_dispositions") else {})})
        if extraction else [],
    }
    result["all_markers_match"] = bool(result["cross_checks"]) and all(
        c["match"] for c in result["cross_checks"])
    store.save_json(case_id, "visual_inspection.json", result)
    store.append_audit(case_id, "visual_inspection",
                       {"evidence_id": evidence_id,
                        "all_markers_match": result["all_markers_match"],
                        "schema_errors": errors,
                        "model": result["model"]},
                       at=result["inspected_at"])
    return result
