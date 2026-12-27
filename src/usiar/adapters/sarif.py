"""Read SARIF 2.1.0 reports emitted by third-party analyzers.

This adapter does not execute scanners. The caller runs a trusted tool (for
example Semgrep or CodeQL) and opts in to importing its report by setting
USIAR_SARIF_FILES to paths inside the project root.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

MAX_REPORT_BYTES = 10 * 1024 * 1024
MAX_REPORTS = 3
MAX_RESULTS = 5000
MAX_MESSAGE_CHARS = 3000


class SarifDetector:
    name = "SARIF 2.1.0 import"

    def detect(self, case: dict[str, Any], project_profile: dict[str, Any]) -> list[dict[str, Any]]:
        root_value = project_profile.get("root")
        if not isinstance(root_value, str) or not root_value:
            return []
        root = Path(root_value).resolve(strict=True)
        configured = os.getenv("USIAR_SARIF_FILES", "")
        if not configured.strip():
            return []
        findings: list[dict[str, Any]] = []
        report_paths = [item for item in configured.split(os.pathsep) if item.strip()][:MAX_REPORTS]
        for raw_path in report_paths:
            unresolved = Path(raw_path)
            unresolved = unresolved if unresolved.is_absolute() else root / unresolved
            if ".." in unresolved.parts:
                raise ValueError("SARIF report path must not contain parent traversal")
            current = unresolved
            while current == root or current.is_relative_to(root):
                if current.is_symlink():
                    raise ValueError("SARIF report path must not traverse symlinks")
                if current == root:
                    break
                current = current.parent
            candidate = unresolved.resolve(strict=True)
            if not candidate.is_relative_to(root) or not candidate.is_file():
                raise ValueError("SARIF report path must be a regular file inside the project root")
            if candidate.stat().st_size > MAX_REPORT_BYTES:
                raise ValueError("SARIF report exceeds the 10 MB size limit")
            payload = json.loads(candidate.read_text(encoding="utf-8"))
            if not isinstance(payload, dict) or payload.get("version") != "2.1.0":
                raise ValueError("only SARIF 2.1.0 reports are supported")
            runs = payload.get("runs", [])
            if not isinstance(runs, list):
                continue
            for run in runs:
                if not isinstance(run, dict):
                    continue
                tool = run.get("tool", {}).get("driver", {}) if isinstance(run.get("tool"), dict) else {}
                tool_name = str(tool.get("name", "unknown analyzer")) if isinstance(tool, dict) else "unknown analyzer"
                tool_version = str(tool.get("version", "")) if isinstance(tool, dict) else ""
                rules = {}
                if isinstance(tool, dict) and isinstance(tool.get("rules"), list):
                    for rule in tool["rules"]:
                        if isinstance(rule, dict) and isinstance(rule.get("id"), str):
                            rules[rule["id"]] = rule
                results = run.get("results", [])
                if not isinstance(results, list):
                    continue
                for result in results:
                    if len(findings) >= MAX_RESULTS:
                        return findings
                    if not isinstance(result, dict):
                        continue
                    rule_id = str(result.get("ruleId", "unknown-rule"))
                    message = result.get("message", {})
                    message_text = message.get("text", "") if isinstance(message, dict) else str(message)
                    message_text = str(message_text)[:MAX_MESSAGE_CHARS]
                    locations = result.get("locations", [])
                    uri = None
                    line = None
                    if isinstance(locations, list) and locations and isinstance(locations[0], dict):
                        physical = locations[0].get("physicalLocation", {})
                        if isinstance(physical, dict):
                            artifact = physical.get("artifactLocation", {})
                            region = physical.get("region", {})
                            if isinstance(artifact, dict):
                                uri = artifact.get("uri")
                            if isinstance(region, dict):
                                line = region.get("startLine")
                    rule = rules.get(rule_id, {})
                    level = str(result.get("level", "warning"))
                    rule_desc = rule.get("shortDescription", {}) if isinstance(rule, dict) else {}
                    if isinstance(rule_desc, dict) and rule_desc.get("text"):
                        message_text = f"{rule_desc['text']}: {message_text}"
                    location = f"{uri}:{line}" if uri and line else (str(uri) if uri else "location unavailable")
                    findings.append({
                        "description": f"{tool_name} finding {rule_id} ({level}) at {location}: {message_text}",
                        "source": f"sarif:{candidate.name}",
                        "component": str(uri) if uri else None,
                        "event_type": "static-analysis-finding",
                        "raw_reference": rule_id,
                        "metadata": {
                            "format": "SARIF 2.1.0", "tool": tool_name,
                            "tool_version": tool_version, "rule_id": rule_id,
                            "level": level, "uri": uri, "start_line": line,
                            "fingerprints": result.get("fingerprints", {}),
                            "properties": result.get("properties", {}),
                        },
                    })
        return findings
