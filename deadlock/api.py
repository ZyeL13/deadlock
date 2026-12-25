"""Agent integration interface.

The surface an external agent uses to put a dispute into DEADLOCK
without touching the core engine:

    client = DeadlockClient()
    client.create_contract(...)
    client.submit_evidence(case_id, "test_report", data, source="ci")
    client.raise_dispute(case_id, claims=[...], objections=[...])
    verdict = client.request_verdict(case_id)
    trail = client.get_audit_trail(case_id)

Builder and auditor agents are separate callers with separate roles;
the contract enforces executor != challenger, objections must
reference captured evidence, and the verdict path is the same
deterministic-gated arbitration as the flagship case.
"""
from __future__ import annotations

import hashlib
import hmac
import json
from pathlib import Path

from . import arbiter_service, protocol
from .contract import AcceptanceCriterion, Contract
from .store import DEFAULT_ROOT, CaseStore


class DeadlockClient:
    """One client per actor. Role authorization is enforced: only the
    contract executor submits evidence and claims, only the challenger
    objects. Registered actors must also present their secret. A
    client without an actor is read/verdict only."""

    def __init__(self, root: Path | str = DEFAULT_ROOT,
                 actor: str | None = None, secret: str | None = None):
        self.store = CaseStore(root)
        self.actor = actor
        self.secret = secret

    def register_actor(self, actor: str, secret: str) -> None:
        """Bind an actor identity to a secret (stored hashed). Once
        registered, role actions require the matching secret: identity
        stops being merely asserted. HMAC-grade shared secret, not
        public-key signatures; see THREAT_MODEL.md."""
        registry_path = self.store.root / "actors.json"
        registry = json.loads(registry_path.read_text()) \
            if registry_path.exists() else {}
        if actor in registry:
            raise FileExistsError(f"actor {actor} already registered")
        registry[actor] = hashlib.sha256(secret.encode()).hexdigest()
        registry_path.write_text(json.dumps(registry, indent=2) + "\n")

    def _verify_identity(self) -> None:
        registry_path = self.store.root / "actors.json"
        if not registry_path.exists() or self.actor is None:
            return
        registry = json.loads(registry_path.read_text())
        expected = registry.get(self.actor)
        if expected is None:
            return
        actual = hashlib.sha256((self.secret or "").encode()).hexdigest()
        if not hmac.compare_digest(actual, expected):
            raise PermissionError(
                f"identity verification failed for actor {self.actor!r}")

    def _require_role(self, case_id: str, role: str) -> None:
        contract = self.store.load_contract(case_id)
        expected = contract.executor if role == "executor" \
            else contract.challenger
        self._verify_identity()
        if self.actor != expected:
            raise PermissionError(
                f"actor {self.actor!r} is not the contract {role} "
                f"({expected!r}) for {case_id}")

    def create_contract(self, case_id: str, title: str, scope: str,
                        executor: str, challenger: str,
                        criteria: list[dict],
                        constraints: list[str] | None = None) -> dict:
        """criteria: [{"id": "AC-1", "description": "...",
                       "required_evidence": ["test_report"]}]"""
        contract = Contract(
            id=case_id, title=title, scope=scope, executor=executor,
            challenger=challenger,
            criteria=[AcceptanceCriterion(
                id=c["id"], description=c["description"],
                required_evidence=list(c["required_evidence"]))
                for c in criteria],
            constraints=constraints or [])
        self.store.create_case(contract)
        return contract.to_dict()

    def submit_evidence(self, case_id: str, type: str, data: bytes,
                        source: str,
                        metadata: dict | None = None) -> dict:
        self._require_role(case_id, "executor")
        record = self.store.add_evidence(case_id, type, data, source,
                                         metadata)
        return record.to_dict()

    def raise_dispute(self, case_id: str, claims: list[str]) -> dict:
        """Executor opens the dispute with its claims. The challenger
        objects separately via object(), under its own identity."""
        self._require_role(case_id, "executor")
        protocol.open_dispute(self.store, case_id, claims)
        return self.store.load_json(case_id, "dispute.json")

    def object(self, case_id: str, statement: str,
               evidence_refs: list[str]) -> dict:
        """Challenger-only objection, attributed to this actor."""
        self._require_role(case_id, "challenger")
        objection = protocol.raise_objection(
            self.store, case_id, self.actor, statement,
            list(evidence_refs))
        return objection.to_dict()

    def advance_round(self, case_id: str) -> dict:
        protocol.advance_round(self.store, case_id)
        return self.store.load_json(case_id, "dispute.json")

    def request_verdict(self, case_id: str, arbiter=None) -> dict:
        """Deterministic checks first; the arbiter (live Nemotron via
        Nebius Token Factory by default) is consulted only if they pass."""
        kwargs = {"arbiter": arbiter} if arbiter is not None else {}
        verdict = arbiter_service.decide(self.store, case_id, **kwargs)
        return verdict.to_dict()

    def get_audit_trail(self, case_id: str) -> dict:
        audit = self.store.load_audit(case_id)
        return {"case_id": case_id, "entries": audit.entries,
                "chain_valid": audit.verify_chain(),
                "checkpoint": self.store.checkpoint(case_id)}

    def verify_case(self, case_id: str) -> dict:
        dispute = protocol.load_dispute(self.store, case_id)
        claims = dispute.executor_claims if dispute else []
        return protocol.verification_report(self.store, case_id, claims)
