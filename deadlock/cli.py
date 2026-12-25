#!/usr/bin/env python3
"""DEADLOCK CLI (Stage 1): inspect cases, evidence, and audit integrity.

  python3 -m deadlock.cli list
  python3 -m deadlock.cli show <case_id>
  python3 -m deadlock.cli verify <case_id>
"""
from __future__ import annotations

import json
import sys

from .store import CaseStore


def main(argv: list[str]) -> int:
    store = CaseStore()
    cmd = argv[1] if len(argv) > 1 else "list"
    if cmd == "list":
        for case_id in store.list_cases():
            contract = store.load_contract(case_id)
            print(f"{case_id}  v{contract.version}  {contract.title}")
        return 0
    if cmd in ("show", "verify") and len(argv) > 2:
        case_id = argv[2]
        contract = store.load_contract(case_id)
        print(json.dumps(contract.to_dict(), indent=2))
        print("\nEvidence:")
        for r in store.evidence_records(case_id):
            print(f"  {r.id}  {r.type}  {r.size_bytes}B  "
                  f"sha256:{r.sha256[:16]}  {r.source}")
        results = store.verify_evidence(case_id)
        ok = all(r["ok"] for r in results)
        print(f"\nIntegrity: {'ALL OK' if ok else 'FAILED'} "
              f"({sum(r['ok'] for r in results)}/{len(results)})")
        for r in results:
            if not r["ok"]:
                print(f"  !! {r['id']} {r['type']}: {r['detail']}")
        audit = store.load_audit(case_id)
        print(f"Audit chain: {'VALID' if audit.verify_chain() else 'BROKEN'}"
              f" ({len(audit.entries)} entries)")
        verdict = store.load_json(case_id, "verdict.json")
        if verdict:
            print(f"Verdict: {verdict.get('outcome')} "
                  f"confidence {verdict.get('confidence')}")
        return 0 if ok and audit.verify_chain() else 1
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
