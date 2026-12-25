"""Validate + capture Grass v2.4.0 phone-gate output as DEADLOCK evidence.

Usage (after running the gate on the phone and saving its full output):
    python3 -m spike.phone_gate path/to/phone-output.txt

Refuses incomplete output: every marker BUILD-REPORT section 50 lists
for the v2.4.0 phone gate must be present (banner v2.4.0, Rust 238,
Go 21, harness 573/573 rss, OUT-OF-CLAIM at 32 KiB, fallback 2/3).
On success the raw bytes are copied verbatim to
spike/evidence/phone-gate-v2.4.0.txt with their sha256 printed, ready
to be added to the case vault as 'phone_verification'. This script
never fabricates or edits evidence; a missing marker is a refusal.
"""
from __future__ import annotations

import hashlib
import re
import sys
from pathlib import Path

MARKERS: list[tuple[str, re.Pattern[str]]] = [
    ("banner v2.4.0", re.compile(r"v2\.4\.0")),
    ("Rust 238", re.compile(r"(?i)rust\D{0,12}238\b|238\D{0,12}rust")),
    ("Go 21", re.compile(r"(?i)\bgo\D{0,12}21\b|21\D{0,12}\bgo\b")),
    ("harness 573/573", re.compile(r"573\s*/\s*573")),
    ("rss", re.compile(r"(?i)\brss\b")),
    ("OUT-OF-CLAIM 32 KiB", re.compile(r"(?i)out-of-claim\D{0,24}32\s*kib")),
    ("fallback 2/3", re.compile(r"(?i)fallback\D{0,24}2\s*/\s*3")),
]

EVIDENCE_PATH = Path(__file__).parent / "evidence" / "phone-gate-v2.4.0.txt"


def missing_markers(text: str) -> list[str]:
    return [name for name, pattern in MARKERS if not pattern.search(text)]


def capture(raw: bytes, dest: Path = EVIDENCE_PATH) -> str:
    """Validate raw phone output; copy verbatim to dest. Returns sha256."""
    text = raw.decode("utf-8", errors="replace")
    missing = missing_markers(text)
    if missing:
        raise ValueError(
            "phone-gate output incomplete, missing markers: "
            + ", ".join(missing)
            + " — not captured as evidence")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(raw)
    return hashlib.sha256(raw).hexdigest()


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__)
        raise SystemExit(2)
    raw = Path(sys.argv[1]).read_bytes()
    try:
        digest = capture(raw)
    except ValueError as exc:
        print(f"REFUSED: {exc}")
        raise SystemExit(1)
    print(f"captured {EVIDENCE_PATH} ({len(raw)} bytes)")
    print(f"sha256 {digest}")
    print("next: add as 'phone_verification' evidence and re-run the Grass case")
