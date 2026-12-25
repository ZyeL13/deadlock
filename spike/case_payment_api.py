"""Spike case fixture: CASE #DLOCK-2027-0428 — 'Fix the payment API bug'.

Mirrors the visual-direction case. Evidence artifacts are real bytes
(diff, test report, logs, screenshot placeholders) captured into the
vault with hashes; scenarios then exercise clean, tampered, and
missing-evidence paths.
"""
from __future__ import annotations

import json
import struct
import zlib

from deadlock.contract import AcceptanceCriterion, Contract
from deadlock.evidence import EvidenceVault

FIXED_TIME = "2027-01-15T10:00:00+00:00"

DIFF = b"""--- a/payments/api.py
+++ b/payments/api.py
@@ -118,7 +118,9 @@ def charge(order):
-    amount = order.total_cents / 100
-    gateway.charge(amount)
+    # Gateway expects integer cents; float division caused rounding
+    # rejections on orders with odd cent totals.
+    gateway.charge(order.total_cents)
+    audit_log.record(order.id, order.total_cents)
"""

TEST_REPORT = json.dumps({
    "suite": "payments", "total": 42, "passed": 42, "failed": 0,
    "duration_s": 18.4, "commit": "9f31c2a",
}).encode()

LOGS = b"""2027-01-15T09:58:01Z INFO  payments.api charge ok order=8812 cents=1999
2027-01-15T09:58:02Z WARN  legacy.exporter retrying batch 44 (pre-existing)
2027-01-15T09:58:03Z INFO  payments.api charge ok order=8813 cents=501
2027-01-15T09:58:04Z INFO  payments.api audit record written order=8813
"""


def _png(width: int, height: int, rgb: tuple[int, int, int]) -> bytes:
    """Minimal valid PNG generated with stdlib only (screenshot stand-in;
    real screenshot capture + visual analysis is Stage 4)."""
    def chunk(tag: bytes, data: bytes) -> bytes:
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    raw = b"".join(b"\x00" + bytes(rgb) * width for _ in range(height))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def build_contract() -> Contract:
    return Contract(
        id="DLOCK-2027-0428",
        title="Fix the payment API bug",
        scope="Payment charges rejected on orders with odd cent totals; "
              "fix the charge path without changing the public API.",
        executor="Executor",
        challenger="Challenger",
        criteria=[
            AcceptanceCriterion(
                id="AC-1",
                description="Charge path fixed; change visible in code diff",
                required_evidence=["code_diff"]),
            AcceptanceCriterion(
                id="AC-2",
                description="Payment test suite passes in full",
                required_evidence=["test_report"]),
            AcceptanceCriterion(
                id="AC-3",
                description="Runtime behaviour evidenced by logs and UI screenshots",
                required_evidence=["logs", "screenshot_before", "screenshot_after"]),
        ],
        constraints=["No public API change", "No new dependencies"],
    )


def build_vault(include: set[str] | None = None) -> EvidenceVault:
    artifacts = {
        "code_diff": (DIFF, "executor:git", {"files_changed": 1, "insertions": 4, "deletions": 2}),
        "test_report": (TEST_REPORT, "executor:ci", {"suite": "payments"}),
        "logs": (LOGS, "executor:runtime", {"window": "2027-01-15T09:58Z"}),
        "screenshot_before": (_png(64, 40, (216, 92, 104)), "executor:browser", {"state": "charge rejected"}),
        "screenshot_after": (_png(64, 40, (85, 201, 149)), "executor:browser", {"state": "charge accepted"}),
    }
    vault = EvidenceVault()
    for ev_type, (data, source, meta) in artifacts.items():
        if include is not None and ev_type not in include:
            continue
        vault.add(ev_type, data, source, meta, captured_at=FIXED_TIME)
    return vault


EXECUTOR_CLAIMS = ["Bug fixed. All tests passed."]
CHALLENGER_OBJECTION = "UI still broken, logs show errors."
