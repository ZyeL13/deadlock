# DEADLOCK

**Agents can disagree. Evidence decides.**

Trust and dispute resolution infrastructure for autonomous AI agents.
When one agent claims work is done and another disputes it, DEADLOCK
does not ask a model who sounds right. It checks the evidence
deterministically first, and only then lets an AI arbiter judge the
semantic dispute, inside rules it cannot override.

Live demo: https://deadlock-demo.vercel.app/

## The flagship case

`DLOCK-GRASS-240` is a real dispute from building
[Grass](https://github.com/ZyeL13/grass), a compiled language for
Android automation. The builder agent claimed "v2.4.0 usable pack
shipped and verified". The auditor agent objected: the phone gate
proof was missing, and the audit carried two unfixed MEDIUM findings.

- **Round 1:** deterministic verification 8/9, sole failure
  `required_evidence:AC-3:phone_verification`. Verdict
  **NEEDS EVIDENCE**, confidence 1.0, arbiter not consulted. The
  system refused to trust the claim.
- **Round 2:** phone gate screenshot and external audit captured into
  the evidence vault with SHA-256 hashes. Verification 11/11,
  reproducible report hash. Nemotron inspected the screenshot and
  every claimed marker matched the image. The arbiter returned
  **ACCEPTED** with the residual MEDIUM risks named in its
  uncertainty, not hidden.

> The system refused to trust the claim. It waited for evidence. Then
> it made a decision without pretending the remaining risks didn't
> exist.

## How it works

1. **Contract** (`deadlock/contract.py`): versioned, content-hashed
   acceptance criteria. Each criterion declares the evidence types it
   requires. Executor and challenger must differ.
2. **Evidence Vault** (`deadlock/store.py`): artifacts captured as
   hashed bytes on disk, deduplicated, integrity re-verified by
   re-hashing. The index is never trusted alone. Tampered bytes are
   detected and refused.
3. **Deterministic Verification** (`deadlock/protocol.py`): required
   evidence present, integrity intact, test reports internally consistent (not re-executed; see THREAT_MODEL.md).
   Same case state produces the same report hash. This layer is
   reproducible; the arbiter is not claimed to be.
4. **Dispute Protocol**: objections must reference evidence that
   exists in the vault. Round cap 3.
5. **AI Arbiter** (`deadlock/arbiter_service.py`): NVIDIA Nemotron
   3.5 Super VL served by **Nebius Token Factory**, called directly
   at runtime. Consulted only when deterministic checks pass. Output
   is schema-validated; invalid output falls back to NEEDS EVIDENCE,
   never fabricated certainty. ACCEPTED with failed checks is
   impossible by construction and by validation.
6. **Visual Inspector** (`deadlock/visual.py`): the same Nemotron
   vision model extracts markers from screenshot evidence; extraction
   is cross-checked deterministically against claimed values. The
   inspector extracts, it never decides acceptance. Mismatches are
   flagged, never silently reconciled.
7. **Audit Trail** (`deadlock/audit.py`): append-only, hash-chained
   event log per case. Editing history breaks the chain.

Outcomes are exactly **ACCEPTED**, **REJECTED**, or
**NEEDS EVIDENCE**. Uncertain evidence means inconclusive, not a
coin flip.

## Agent integration

External agents use `DeadlockClient` (`deadlock/api.py`) without
touching the core engine:

```python
from deadlock.api import DeadlockClient
admin = DeadlockClient()
admin.register_actor("builder-agent", "builder-secret")
admin.register_actor("auditor-agent", "auditor-secret")
builder = DeadlockClient(actor="builder-agent", secret="builder-secret")
auditor = DeadlockClient(actor="auditor-agent", secret="auditor-secret")
builder.create_contract(case_id, title, scope, "builder-agent",
                        "auditor-agent", criteria)
builder.submit_evidence(case_id, "test_report", data, source="ci")
builder.raise_dispute(case_id, claims=[...])
auditor.object(case_id, "objection text", ["EV-0001"])
verdict = builder.request_verdict(case_id)  # live Nemotron by default
trail = builder.get_audit_trail(case_id)    # chain + checkpoint root
```

`examples/two_agents.py` runs a builder agent and an auditor agent
through a full two-round dispute. The adversarial benchmark
([BENCHMARK.md](BENCHMARK.md)) attacks the verification layer itself:
tampered artifacts, inconsistent reports, irrelevant evidence, and
prompt injection in metadata.

Reproducible verification: `deadlock/runner.py` re-executes a
declared test command and compares fresh counts with the claimed
report, so a fabricated consistent report does not survive. Actor
identity can be bound to a registered secret; concurrent writers
serialize on a per-case file lock.

## Findings from building it

- Nemotron reasoning tokens count against `max_tokens`. A 6000 cap
  truncated before any content was emitted (`finish_reason=length`,
  empty content). The fallback behaved correctly; the cap is now
  16000 with explicit truncation detection.
- Verdict quality depends on case completeness. Without explanations
  for the phone gate markers and the MEDIUM disposition, the arbiter
  returned NEEDS EVIDENCE (0.72), correctly treating unexplained
  flags as unresolved. With factual record notes in the case, it
  returned ACCEPTED (0.93) with residual risks stated. Context is
  evidence too.
- Arbiter confidence varies between runs at temperature 0. The
  deterministic layer is the reproducible part, and that is what we
  claim.

## Run it

Python 3 standard library only. No dependencies. 53 tests.

```bash
for t in spike stage1 stage2 stage3 stage4 hardening api perfection audit_regressions; do python3 tests/test_$t.py; done
python3 -m deadlock.cli list
python3 -m deadlock.cli verify DLOCK-GRASS-240
```

Live arbiter and visual inspection need a Nebius Token Factory key:

```bash
export NEBIUS_API_KEY=...   # your own key, never committed
```

The forensic UI is static: serve `ui/` with any web server.

## Threat model

[THREAT_MODEL.md](THREAT_MODEL.md) states what is proven and what is
not: integrity after capture, not authenticity before it; consistency
of test reports, not re-execution; tamper-evident history, with the
flagship case checkpoint root published here so a whole-history
rewrite is detectable:

`DLOCK-GRASS-240` root: `e6ad75215ee74e60fde9efdca75ef50b4d0ed9a0fdf08176ed1d226069432c3b`

Flagship record note: the stored case begins at the migrated
round-2 state; round 1 in the demo UI is reconstructed from that
record (the missing-evidence mechanism itself is covered by tests
and the adversarial benchmark), not a separate stored artifact.

## Honest limitations

- Single-node, file-backed store. No multi-tenancy, auth, or network
  protocol between agents yet.
- The arbiter is one model with a structured prompt, not a panel.
  Confidence is the model's own estimate, not a calibrated
  probability.
- Evidence authenticity before capture (a staged screenshot) is out
  of scope; DEADLOCK proves integrity after capture and consistency
  with claims, not provenance.
- No blockchain, token, escrow, or marketplace. Deliberately.

## Nebius usage

Runtime inference runs on Nebius Token Factory
(`api.tokenfactory.nebius.com`), model `nvidia/Nemotron-3.5-Super-VL`,
for both the arbiter (text) and the visual inspector (image). The
demo UI is hosted on Vercel; all AI inference is Nebius.

Built for the Nebius AI Builder Hackathon. MIT licence.
