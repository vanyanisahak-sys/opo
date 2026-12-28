"""Provider-neutral OpenAI-compatible chat gateway.

No provider is contacted unless a complete role configuration is present.
Responses are untrusted suggestions; callers must validate their schema and
must never execute returned commands directly.
"""
from __future__ import annotations

import asyncio
import json
import os
from typing import Any, Callable

import httpx

ROLES = ("explorer", "theorist", "skeptic", "synthesizer")


class ProviderError(RuntimeError):
    """A provider request or response failed validation."""


class ProviderCancelled(RuntimeError):
    """The caller cancelled research while provider requests were in flight."""


class ChatGateway:
    def __init__(
        self,
        timeout: float = 60.0,
        max_response_bytes: int = 1_000_000,
        cancel_poll_interval: float = 1.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        if timeout <= 0:
            raise ValueError("provider timeout must be positive")
        if max_response_bytes < 1:
            raise ValueError("provider response limit must be positive")
        if cancel_poll_interval <= 0:
            raise ValueError("provider cancellation poll interval must be positive")
        self.timeout = timeout
        self.max_response_bytes = max_response_bytes
        self.cancel_poll_interval = cancel_poll_interval
        self.transport = transport

    def configured_roles(self) -> list[str]:
        return [
            role for role in ROLES
            if (os.getenv(f"USIAR_{role.upper()}_BASE_URL") or os.getenv("USIAR_BASE_URL"))
            and (os.getenv(f"USIAR_{role.upper()}_MODEL") or os.getenv("USIAR_MODEL"))
        ]

    async def _call(
        self,
        client: httpx.AsyncClient,
        role: str,
        system: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        prefix = f"USIAR_{role.upper()}_"
        base = (os.getenv(f"{prefix}BASE_URL") or os.environ["USIAR_BASE_URL"]).rstrip("/")
        model = os.getenv(f"{prefix}MODEL") or os.environ["USIAR_MODEL"]
        key = os.getenv(f"{prefix}API_KEY") or os.getenv("USIAR_API_KEY")
        url = base if base.endswith("/chat/completions") else base + "/chat/completions"
        body = {
            "model": model,
            "temperature": 0.2 if role == "skeptic" else 0.35,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
            ],
        }
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if key:
            headers["Authorization"] = f"Bearer {key}"

        try:
            chunks: list[bytes] = []
            response_size = 0
            async with client.stream("POST", url, json=body, headers=headers) as response:
                response.raise_for_status()
                async for chunk in response.aiter_bytes():
                    response_size += len(chunk)
                    if response_size > self.max_response_bytes:
                        raise ProviderError(f"{role}: response exceeds configured size limit")
                    chunks.append(chunk)
            envelope = json.loads(b"".join(chunks))
            content = envelope["choices"][0]["message"]["content"]
            if not isinstance(content, str):
                raise ProviderError(f"{role}: provider returned non-text content")
            parsed = _parse_json_object(content)
            parsed["_provider"] = {"role": role, "model": model, "endpoint": base}
            return parsed
        except ProviderError:
            raise
        except (
            httpx.HTTPError,
            KeyError,
            IndexError,
            json.JSONDecodeError,
            UnicodeDecodeError,
            TypeError,
        ) as exc:
            raise ProviderError(
                f"{role}: provider request or response failed: {type(exc).__name__}"
            ) from exc

    async def run_roles_async(
        self,
        prompts: dict[str, str],
        payload: dict[str, Any],
        cancel_check: Callable[[], bool] | None = None,
    ) -> dict[str, dict[str, Any]]:
        configured = [role for role in prompts if role in self.configured_roles()]
        results: dict[str, dict[str, Any]] = {}
        errors: dict[str, str] = {}
        if not configured:
            return {"_errors": {"gateway": "no model roles configured"}}

        connection_limit = min(4, len(configured))
        limits = httpx.Limits(
            max_connections=connection_limit,
            max_keepalive_connections=connection_limit,
        )
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(self.timeout),
            limits=limits,
            transport=self.transport,
            follow_redirects=False,
        ) as client:
            tasks = {
                asyncio.create_task(self._call(client, role, prompts[role], payload)): role
                for role in configured
            }
            pending = set(tasks)
            try:
                while pending:
                    if cancel_check is not None and await asyncio.to_thread(cancel_check):
                        raise ProviderCancelled("research cancellation requested during provider request")
                    done, pending = await asyncio.wait(
                        pending,
                        timeout=self.cancel_poll_interval if cancel_check is not None else None,
                        return_when=asyncio.FIRST_COMPLETED,
                    )
                    for task in done:
                        role = tasks[task]
                        try:
                            results[role] = task.result()
                        except ProviderError as exc:
                            errors[role] = str(exc)
            finally:
                # Cancelling an httpx task closes its in-flight response stream.
                for task in pending:
                    task.cancel()
                if pending:
                    await asyncio.gather(*pending, return_exceptions=True)

        if errors:
            results["_errors"] = errors
        return results

    def run_roles(
        self,
        prompts: dict[str, str],
        payload: dict[str, Any],
        cancel_check: Callable[[], bool] | None = None,
    ) -> dict[str, dict[str, Any]]:
        """Synchronous engine entry point; async callers can use run_roles_async."""
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(self.run_roles_async(prompts, payload, cancel_check))
        raise RuntimeError(
            "ChatGateway.run_roles cannot run inside an active event loop; use run_roles_async"
        )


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
