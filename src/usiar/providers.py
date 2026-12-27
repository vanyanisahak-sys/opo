"""Provider-neutral OpenAI-compatible chat gateway.

No provider is contacted unless a complete role configuration is present.
Responses are untrusted suggestions; callers must validate their schema and
must never execute returned commands directly.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

ROLES = ("explorer", "theorist", "skeptic", "synthesizer")


class ProviderError(RuntimeError):
    pass


class ChatGateway:
    def __init__(self, timeout: float = 60.0, max_response_bytes: int = 1_000_000):
        self.timeout = timeout
        self.max_response_bytes = max_response_bytes

    def configured_roles(self) -> list[str]:
        return [role for role in ROLES if (os.getenv(f"USIAR_{role.upper()}_BASE_URL") or os.getenv("USIAR_BASE_URL")) and (os.getenv(f"USIAR_{role.upper()}_MODEL") or os.getenv("USIAR_MODEL"))]

    def _call(self, role: str, system: str, payload: dict[str, Any]) -> dict[str, Any]:
        prefix = f"USIAR_{role.upper()}_"
        base = (os.getenv(f"{prefix}BASE_URL") or os.environ["USIAR_BASE_URL"]).rstrip("/")
        model = os.getenv(f"{prefix}MODEL") or os.environ["USIAR_MODEL"]
        key = os.getenv(f"{prefix}API_KEY") or os.getenv("USIAR_API_KEY")
        url = base if base.endswith("/chat/completions") else base + "/chat/completions"
        body = json.dumps({
            "model": model, "temperature": 0.2 if role == "skeptic" else 0.35,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
            ],
        }).encode()
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if key:
            headers["Authorization"] = f"Bearer {key}"
        request = urllib.request.Request(url, data=body, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                raw = response.read(self.max_response_bytes + 1)
            if len(raw) > self.max_response_bytes:
                raise ProviderError(f"{role}: response exceeds configured size limit")
            envelope = json.loads(raw)
            content = envelope["choices"][0]["message"]["content"]
            if not isinstance(content, str):
                raise ProviderError(f"{role}: provider returned non-text content")
            parsed = _parse_json_object(content)
            parsed["_provider"] = {"role": role, "model": model, "endpoint": base}
            return parsed
        except (urllib.error.URLError, TimeoutError, KeyError, IndexError, json.JSONDecodeError, TypeError) as exc:
            raise ProviderError(f"{role}: provider request or response failed: {type(exc).__name__}") from exc

    def run_roles(self, prompts: dict[str, str], payload: dict[str, Any]) -> dict[str, dict[str, Any]]:
        configured = [role for role in prompts if role in self.configured_roles()]
        results: dict[str, dict[str, Any]] = {}
        errors: dict[str, str] = {}
        if not configured:
            return {"_errors": {"gateway": "no model roles configured"}}
        with ThreadPoolExecutor(max_workers=min(4, len(configured))) as pool:
            futures = {pool.submit(self._call, role, prompts[role], payload): role for role in configured}
            for future in as_completed(futures):
                role = futures[future]
                try:
                    results[role] = future.result()
                except ProviderError as exc:
                    errors[role] = str(exc)
        if errors:
            results["_errors"] = errors
        return results


def _parse_json_object(content: str) -> dict[str, Any]:
    text = content.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        text = "\n".join(line for line in lines if not line.strip().startswith("```"))
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ProviderError("model response is not a JSON object")
    value = json.loads(text[start:end + 1])
    if not isinstance(value, dict):
        raise ProviderError("model response root must be an object")
    return value
