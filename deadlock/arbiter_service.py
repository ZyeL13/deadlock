"""Stage 3: Token Factory Arbiter integrated with the protocol.

Gate: verdict terstruktur — every decision path produces a schema-valid
Verdict recorded in the store with an audit entry:
- Failed deterministic checks -> NEEDS EVIDENCE, arbiter NOT consulted.
- Checks pass -> arbiter decides the semantic dispute; its output must
  match the structured schema or the verdict falls back to
  NEEDS EVIDENCE (never fabricated certainty).
- The arbiter cannot override deterministic facts: ACCEPTED with
  failed checks is impossible by construction and by Verdict.validate().
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from . import protocol
from .store import CaseStore
from .verdict import OUTCOMES, Verdict

# Transport: direct Token Factory HTTPS when NEBIUS_API_KEY is set (public
# use); otherwise a local connector helper that carries the key from a
# secure vault (DEADLOCK_TF_HELPER overrides the helper path).
HELPER = Path(os.environ.get(
    "DEADLOCK_TF_HELPER",
    str(Path.home() / ("workspace/custom-connectors/"
                       "custom.nebius-tokenfactory/bin/nebius_tf.py"))))
MODEL = "nvidia/Nemotron-3.5-Super-VL"
TF_URL = "https://api.tokenfactory.nebius.com/v1/chat/completions"


def chat_completion(body: dict) -> dict:
    """POST one chat completion to Nebius Token Factory."""
    api_key = os.environ.get("NEBIUS_API_KEY")
    if api_key:
        req = urllib.request.Request(
            TF_URL, data=json.dumps(body).encode(), method="POST",
            headers={"Content-Type": "application/json",
                     "Authorization": f"Bearer {api_key}"})
        with urllib.request.urlopen(req, timeout=300) as resp:
            return json.loads(resp.read())
    with tempfile.NamedTemporaryFile("w", suffix=".json",
                                     delete=False) as f:
        json.dump(body, f)
        body_path = f.name
    try:
        out = subprocess.run([sys.executable, str(HELPER), "chat", body_path],
                             capture_output=True, text=True, timeout=300)
    finally:
        os.unlink(body_path)
    if out.returncode != 0:
        raise RuntimeError(
            f"Token Factory call failed: {(out.stderr or out.stdout)[:500]}")
    return json.loads(out.stdout)

SYSTEM_PROMPT = (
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


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def case_summary(store: CaseStore, case_id: str, report: dict) -> dict:
    contract = store.load_contract(case_id)
    dispute = protocol.load_dispute(store, case_id)
    return {
        "contract": contract.to_dict(),
        "executor_claims": dispute.executor_claims if dispute else [],
        "objections": [o.to_dict() for o in dispute.objections]
        if dispute else [],
        "evidence_captured": [
            {"id": r.id, "type": r.type, "sha256": r.sha256[:16],
             "source": r.source, "metadata": r.metadata}
            for r in store.evidence_records(case_id)],
        "deterministic_checks": report["checks"],
        "verification_report_hash": report["report_hash"],
        # Factual record notes (dispositions, marker meanings) kept with
        # the case; without them the arbiter correctly treats unexplained
        # flags as unresolved (verified 25 Dec 2026).
        "record_notes": store.load_json(case_id, "notes.json") or {},
        "visual_inspection": store.load_json(case_id,
                                             "visual_inspection.json"),
    }


def validate_arbiter_output(raw) -> tuple[dict | None, list[str]]:
    errors = []
    if not isinstance(raw, dict):
        return None, ["arbiter output is not a JSON object"]
    if raw.get("outcome") not in OUTCOMES:
        errors.append(f"outcome must be one of {OUTCOMES}")
    conf = raw.get("confidence")
    if isinstance(conf, bool) or not isinstance(conf, (int, float)) \
            or not (0.0 <= conf <= 1.0):
        errors.append("confidence must be a number within [0, 1]")
    if not isinstance(raw.get("uncertainty"), str) \
            or not raw["uncertainty"].strip():
        errors.append("uncertainty must be a non-empty string")
    reasoning = raw.get("reasoning")
    if not isinstance(reasoning, list) or not reasoning \
            or not all(isinstance(r, str) and r.strip() for r in reasoning):
        errors.append("reasoning must be a non-empty list of strings")
    return (None, errors) if errors else (raw, [])


def token_factory_arbiter(summary: dict) -> dict:
    """Live Nemotron call via the custom.nebius-tokenfactory connector.
    The API key never leaves the Secure Vault; the helper carries only
    the surrogate."""
    body = {
        "model": MODEL,
        "temperature": 0,
        # Nemotron reasoning tokens count against max_tokens; a tight cap
        # truncates before any content is emitted (verified 25 Dec 2026:
        # 6000 cap -> finish_reason=length, empty content).
        "max_tokens": 16000,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user",
             "content": "Case:\n" + json.dumps(summary, indent=2)},
        ],
    }
    resp = chat_completion(body)
    choice = resp["choices"][0]
    if choice.get("finish_reason") == "length":
        raise RuntimeError("arbiter output truncated (finish_reason=length); "
                           "reasoning exhausted max_tokens")
    content = choice["message"]["content"]
    parsed = json.loads(content)
    parsed["_model"] = resp.get("model")
    parsed["_usage"] = resp.get("usage", {})
    return parsed


def decide(store: CaseStore, case_id: str, arbiter=token_factory_arbiter,
           at: str | None = None) -> Verdict:
    decided_at = at or _now()
    contract = store.load_contract(case_id)
    if protocol.load_dispute(store, case_id) is None:
        raise ValueError(f"no dispute open for {case_id}; "
                         "a verdict requires a dispute")
    report = protocol.run_verification(store, case_id, at=decided_at)
    # Finality: same case state (same report hash) returns the recorded
    # verdict instead of re-rolling the arbiter. Verdict shopping by
    # repetition is not a feature.
    existing = store.load_json(case_id, "verdict.json")
    if existing and existing.get("verification_report_hash") \
            == report["report_hash"]:
        from .verdict import Verdict as _V
        return _V(outcome=existing["outcome"],
                  contract_id=existing["contract_id"],
                  contract_hash=existing["contract_hash"],
                  evidence_refs=existing["evidence_refs"],
                  deterministic_checks=existing["deterministic_checks"],
                  ai_analysis=existing.get("ai_analysis"),
                  confidence=existing["confidence"],
                  uncertainty=existing["uncertainty"],
                  rationale=existing["rationale"],
                  decided_at=existing["decided_at"])
    # Visual mismatch blocks acceptance deterministically.
    visual = store.load_json(case_id, "visual_inspection.json")
    if visual is not None and not visual.get("all_markers_match"):
        report = {**report, "all_passed": False,
                  "checks": report["checks"] + [{
                      "name": "visual_inspection:markers",
                      "passed": False,
                      "detail": "visual inspection markers do not match "
                                "claimed evidence",
                      "evidence_refs": [visual.get("evidence_id")]}]}
    evidence_refs = [r.id for r in store.evidence_records(case_id)]

    if not report["all_passed"]:
        failed = [c for c in report["checks"] if not c["passed"]]
        verdict = Verdict(
            outcome="NEEDS EVIDENCE",
            contract_id=case_id,
            contract_hash=contract.content_hash(),
            evidence_refs=evidence_refs,
            deterministic_checks=report["checks"],
            ai_analysis=None,
            confidence=1.0,
            uncertainty="Deterministic verification failed; acceptance is "
                        "blocked until the failed checks pass.",
            rationale="Arbiter not consulted. Failed checks: "
                      + "; ".join(f"{c['name']} ({c['detail']})"
                                  for c in failed),
            decided_at=decided_at,
        )
    else:
        summary = case_summary(store, case_id, report)
        try:
            raw = arbiter(summary)
        except Exception as exc:  # arbiter unreachable -> inconclusive
            raw = {"_error": str(exc)}
        analysis, errors = validate_arbiter_output(raw)
        if analysis is None:
            verdict = Verdict(
                outcome="NEEDS EVIDENCE",
                contract_id=case_id,
                contract_hash=contract.content_hash(),
                evidence_refs=evidence_refs,
                deterministic_checks=report["checks"],
                ai_analysis={"provider": "token-factory", "model": MODEL,
                             "raw_invalid": True, "errors": errors},
                confidence=1.0,
                uncertainty="Arbiter output failed schema validation; "
                            "no verdict is fabricated from invalid output.",
                rationale="Deterministic checks passed but arbiter output "
                          "was invalid: " + "; ".join(errors),
                decided_at=decided_at,
            )
        else:
            verdict = Verdict(
                outcome=analysis["outcome"],
                contract_id=case_id,
                contract_hash=contract.content_hash(),
                evidence_refs=evidence_refs,
                deterministic_checks=report["checks"],
                ai_analysis={
                    "provider": "token-factory",
                    "model": analysis.get("_model", MODEL),
                    "usage": analysis.get("_usage", {}),
                    "recommendation": analysis["outcome"],
                    "confidence": analysis["confidence"],
                    "uncertainty": analysis["uncertainty"],
                    "reasoning": analysis["reasoning"],
                },
                confidence=float(analysis["confidence"]),
                uncertainty=analysis["uncertainty"],
                rationale=" ".join(analysis["reasoning"]),
                decided_at=decided_at,
            )

    errors = verdict.validate()
    if errors:
        raise AssertionError(f"invalid verdict constructed: {errors}")
    payload = verdict.to_dict()
    payload["reproducibility_hash"] = verdict.reproducibility_hash()
    payload["verification_report_hash"] = report["report_hash"]
    store.save_json(case_id, "verdict.json", payload)
    store.append_audit(case_id, "verdict_recorded",
                       {"outcome": verdict.outcome,
                        "confidence": verdict.confidence,
                        "reproducibility_hash": payload["reproducibility_hash"],
                        "arbiter_consulted": verdict.ai_analysis is not None},
                       at=decided_at)
    return verdict
