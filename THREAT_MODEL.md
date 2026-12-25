# DEADLOCK Threat Model

What DEADLOCK proves, what it does not, and who it defends against.
Written plainly because a system that sells evidence-first arbitration
must state the limits of its own evidence.

## Assets

- Contract terms and acceptance criteria
- Evidence artifacts and their integrity
- Verification results and verdicts
- The audit history of a case

## Adversaries

1. **A dishonest executor** claiming work is done without proof, or
   with proof that does not match the claim.
2. **A dishonest challenger** objecting without evidence, or with
   evidence that does not exist.
3. **A manipulator of stored artifacts** altering evidence, contracts,
   or history after capture.
4. **A prompt injector** embedding instructions in evidence content
   (screenshot text, metadata, report fields) to steer the arbiter.
5. **The store owner** rewriting the whole case history consistently.

## What is proven

- **Integrity after capture.** Evidence bytes are SHA-256 hashed at
  capture and re-hashed from disk on every verify. Altered bytes are
  detected; the index alone is never trusted.
- **Contract immutability.** Contracts are content-hashed; a stored
  contract whose hash does not match is refused. Amendments are new
  versions; priors are never overwritten.
- **Deterministic reproducibility.** The same case state produces the
  same verification report hash. Failed checks block acceptance
  regardless of arbiter opinion; the arbiter is not consulted.
- **Objection accountability.** Objections must reference evidence
  that exists in the vault.
- **History tamper-evidence.** The audit log is hash-chained; editing
  an entry without recomputing the chain is detected. The case
  checkpoint root hash (contract + evidence bytes + audit head),
  published outside the store, makes even a consistent whole-history
  rewrite detectable against the published root.
- **Path safety.** Case, evidence, and file identifiers are validated
  against a strict alphabet before becoming filesystem paths. Writes
  are atomic (temp file, fsync, rename).

## What is NOT proven

- **Authenticity before capture.** A screenshot can be staged before
  it enters the vault. DEADLOCK proves the bytes did not change after
  capture and that their content is consistent with the claims, not
  that the depicted event truly happened. Provenance (device
  attestation, signed capture) is future work.
- **Test report truth, unless re-run.** Consistency checks alone do
  not prove a report. `deadlock/runner.py` re-executes a declared
  test command (supplied by the caller, never taken from evidence
  content) and compares fresh counts against the claimed report; a
  fabricated consistent report fails that comparison. The flagship
  case records `fresh_run: false` openly because its counts came
  from the build report, not a DEADLOCK re-run.
- **Arbiter correctness.** The arbiter is one model at temperature 0;
  its confidence varies between runs and is not a calibrated
  probability. Schema validation and deterministic gating bound the
  damage of a bad arbiter output; they do not make the arbiter right.
- **Prompt injection immunity.** Evidence content reaches the arbiter
  as data inside a structured case summary, and the arbiter cannot
  override deterministic facts. A sufficiently crafted artifact could
  still bias semantic judgment. The adversarial benchmark measures
  this; it is not claimed solved.
- **Owner rewrite without a published checkpoint.** If no root hash
  was published externally, the store owner can rewrite history
  consistently. Publish the checkpoint (repo, demo, signed message)
  at verdict time.
- **Availability and multi-tenancy.** Single-node file store with
  per-case file locking and atomic writes; concurrent writers on one
  host serialize safely. Actor identity uses registered shared
  secrets (hashed at rest), not public-key signatures, and there is
  no network transport. Not yet safe to expose to untrusted network
  callers.

## Design stance

Uncertain evidence produces NEEDS EVIDENCE, not a guess. Every
verdict states its uncertainty. The deterministic layer is the part
that is reproducible, and that is the part we claim.
