"""AI Arbiter (spike): provider abstraction over model inference.

- MockArbiter: deterministic stand-in used until Nebius credits land.
  Clearly labelled; never presented as a real model call.
- TokenFactoryArbiter: direct runtime call to the Nebius Token Factory
  inference API (OpenAI-compatible /chat/completions), model
  nvidia/Nemotron-3.5-Super-VL. Requires NEBIUS_API_KEY. This is the
  mandatory sponsor-tech leg: inference is invoked directly, never
  routed through a third-party provider.

The arbiter receives deterministic check results as facts and agent
statements as claims. It returns structured reasoning; it cannot
override a failed deterministic check (enforced in verdict assembly).
"""
from __future__ import annotations

import json
import os
import urllib.request

TOKEN_FACTORY_BASE = "https://api.tokenfactory.nebius.com/v1"
DEFAULT_MODEL = "nvidia/Nemotron-3.5-Super-VL"

ARBITER_SYSTEM = (
    "You are the DEADLOCK AI Arbiter. Deterministic check results are facts. "
    "Agent statements are unverified claims. Decide only the semantic dispute. "
    "Respond with JSON only: {\"recommendation\": \"ACCEPTED\"|\"REJECTED\"|"
    "\"NEEDS EVIDENCE\", \"confidence\": 0..1, \"uncertainty\": str, "
    "\"reasoning\": [str]}. Never invent facts not present in the evidence."
)


class MockArbiter:
    name = "mock-arbiter (no model call — credits pending)"

    def analyze(self, case: dict) -> dict:
        objections = case["dispute"]["objections"]
        return {
            "provider": self.name,
            "model": None,
            "recommendation": "ACCEPTED",
            "confidence": 0.82,
            "uncertainty": (
                "Screenshot evidence is captured and hashed but not yet "
                "machine-inspected (visual analysis is Stage 4); semantic "
                "judgment rests on diff, test report, and logs."),
            "reasoning": [
                "All deterministic checks passed: required evidence present, "
                "integrity hashes match, test report 42/42, executor claim "
                "consistent with the report.",
                f"{len(objections)} objection(s) admitted with evidence references; "
                "the log line cited by the challenger is a pre-existing warning "
                "from an unrelated module, not a payment-path error.",
                "No evidence contradicts the completion claim; remaining "
                "uncertainty is visual, hence confidence below 0.9.",
            ],
        }


class TokenFactoryArbiter:
    name = "nebius-token-factory"

    def __init__(self, api_key: str | None = None, model: str = DEFAULT_MODEL,
                 base_url: str = TOKEN_FACTORY_BASE, timeout_s: int = 60):
        self.api_key = api_key or os.environ.get("NEBIUS_API_KEY")
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.timeout_s = timeout_s

    def analyze(self, case: dict) -> dict:
        if not self.api_key:
            raise RuntimeError(
                "NEBIUS_API_KEY not set — Token Factory leg waits for "
                "Builder Program credits (Stage 3 gate)")
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": ARBITER_SYSTEM},
                {"role": "user", "content": json.dumps(case, sort_keys=True)},
            ],
            "temperature": 0,
            "response_format": {"type": "json_object"},
        }
        request = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(payload).encode(),
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=self.timeout_s) as response:
            body = json.loads(response.read().decode())
        content = body["choices"][0]["message"]["content"]
        analysis = json.loads(content)
        analysis["provider"] = self.name
        analysis["model"] = self.model
        analysis["usage"] = body.get("usage")
        return analysis
