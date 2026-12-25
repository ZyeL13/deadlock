#!/usr/bin/env python3
"""Stage 4 probe: Nemotron visual inspection of the Grass phone-gate
screenshot. Sends the image as a base64 data URI via the
custom.nebius-tokenfactory connector; asks for marker extraction only,
no acceptance judgment (that belongs to deterministic checks + arbiter).
"""
import base64
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from spike.case_grass import PHONE_SCREENSHOT

HELPER = Path.home() / ("workspace/custom-connectors/"
                        "custom.nebius-tokenfactory/bin/nebius_tf.py")

img_b64 = base64.b64encode(PHONE_SCREENSHOT.read_bytes()).decode()
print(f"image bytes: {PHONE_SCREENSHOT.stat().st_size}, b64 chars: {len(img_b64)}")

body = {
    "model": "nvidia/Nemotron-3.5-Super-VL",
    "temperature": 0,
    "response_format": {"type": "json_object"},
    "messages": [
        {"role": "system", "content":
         "You are the visual evidence inspector in DEADLOCK. Extract only "
         "what is visibly present in the image. Never invent values. If a "
         "field is not readable, say null. Respond with JSON only."},
        {"role": "user", "content": [
            {"type": "text", "text":
             "This screenshot is claimed to be a Grass v2.4.0 phone gate "
             "run on Android/Termux. Extract: app_name_and_version, "
             "platform, rust_tests_passed, go_tests_passed, "
             "harness_passed, harness_leak_fail, out_of_claim_ulimit, "
             "fallback_ratio, overall_result_line. Also list any visible "
             "failure or error lines in visible_failures (empty list if "
             "none). JSON keys exactly as named."},
            {"type": "image_url",
             "image_url": {"url": f"data:image/jpeg;base64,{img_b64}"}},
        ]},
    ],
}

with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
    json.dump(body, f)
    body_path = f.name

t0 = time.time()
out = subprocess.run([sys.executable, str(HELPER), "chat", body_path],
                     capture_output=True, text=True, timeout=300)
elapsed = time.time() - t0
if out.returncode != 0:
    print("CALL FAILED:", (out.stderr or out.stdout)[:1500])
    raise SystemExit(1)

resp = json.loads(out.stdout)
content = resp["choices"][0]["message"]["content"]
print(f"latency: {elapsed:.1f}s")
print("model:", resp.get("model"))
print("usage:", resp.get("usage"))
print("extraction:")
print(content)

result = {"model": resp.get("model"), "usage": resp.get("usage"),
          "latency_s": round(elapsed, 1), "extraction": json.loads(content)}
Path(__file__).with_name("visual-phone-gate.json").write_text(
    json.dumps(result, indent=2))
print("written spike/visual-phone-gate.json")
