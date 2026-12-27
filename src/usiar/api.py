"""Small loopback-first HTTP API for local integrations and automation."""
from __future__ import annotations

import hmac
import ipaddress
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from .contracts import ProblemCase
from .engine import ResearchEngine
from .knowledge import KnowledgeStore
from .plugins import PluginRegistry

MAX_BODY = 1_000_000


def _is_loopback(host: str) -> bool:
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def create_server(host: str = "127.0.0.1", port: int = 8765, db_path: str | None = None) -> ThreadingHTTPServer:
    token = os.getenv("USIAR_API_TOKEN")
    if not _is_loopback(host) and not token:
        raise ValueError("non-loopback binding requires USIAR_API_TOKEN")
    store = KnowledgeStore(db_path or os.getenv("USIAR_DB", ".usiar/knowledge.sqlite3"))
    engine = ResearchEngine(store, plugins=PluginRegistry().discover())

    class Handler(BaseHTTPRequestHandler):
        server_version = "USIAR/0.1"

        def _authorized(self) -> bool:
            if not token:
                return _is_loopback(self.client_address[0])
            supplied = self.headers.get("Authorization", "")
            return hmac.compare_digest(supplied, f"Bearer {token}")

        def _send(self, status: int, value: dict[str, Any]) -> None:
            raw = json.dumps(value, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self) -> None:  # noqa: N802
            if not self._authorized():
                self._send(401, {"error": "unauthorized"})
                return
            if self.path == "/health":
                self._send(200, {"status": "ok", "version": "0.1.0"})
            elif self.path == "/v1/plugins":
                self._send(200, {"plugins": engine.plugins.names(), "errors": engine.plugins.errors})
            else:
                self._send(404, {"error": "not_found"})

        def do_POST(self) -> None:  # noqa: N802
            if not self._authorized():
                self._send(401, {"error": "unauthorized"})
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if length <= 0 or length > MAX_BODY:
                    self._send(413, {"error": "invalid_body_size"})
                    return
                value = json.loads(self.rfile.read(length))
                if not isinstance(value, dict):
                    raise ValueError("request body must be a JSON object")
                if self.path == "/v1/research":
                    case_value = value.get("case")
                    if not isinstance(case_value, dict):
                        raise ValueError("case object is required")
                    case = ProblemCase.from_dict(case_value)
                    include_context = value.get("include_source_context", False)
                    if not isinstance(include_context, bool):
                        raise ValueError("include_source_context must be a boolean")
                    verification = value.get("verification")
                    if verification is not None and not isinstance(verification, dict):
                        raise ValueError("verification must be an object")
                    verification = verification or {}
                    report = engine.research(
                        case, value.get("project_root"), include_context,
                        verification.get("image"), verification.get("command"),
                        int(verification.get("timeout", 300)),
                    )
                    self._send(200, report.to_dict())
                elif self.path == "/v1/knowledge/search":
                    query = value.get("query")
                    if not isinstance(query, str) or not query.strip():
                        raise ValueError("non-empty query is required")
                    self._send(200, {"results": store.search(query, int(value.get("limit", 10)))})
                elif self.path == "/v1/knowledge/propose":
                    pattern = value.get("pattern")
                    if not isinstance(pattern, dict):
                        raise ValueError("pattern object is required")
                    pattern = dict(pattern)
                    pattern["status"] = "proposed"
                    self._send(201, {"pattern_id": store.add(pattern), "status": "proposed"})
                else:
                    self._send(404, {"error": "not_found"})
            except (ValueError, TypeError, json.JSONDecodeError) as exc:
                self._send(400, {"error": str(exc)})
            except Exception as exc:
                self._send(500, {"error": "internal_error", "type": type(exc).__name__})

        def log_message(self, format: str, *args: Any) -> None:
            # Avoid logging request bodies, authorization headers, or project data.
            return

    return ThreadingHTTPServer((host, port), Handler)


def serve(host: str = "127.0.0.1", port: int = 8765, db_path: str | None = None) -> None:
    server = create_server(host, port, db_path)
    try:
        server.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
