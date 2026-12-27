"""Discovery of trusted, install-time USIAR extension points.

Plugins execute inside the USIAR process. Install only reviewed packages; a
future out-of-process plugin protocol is required for untrusted extensions.
"""
from __future__ import annotations

from importlib.metadata import entry_points
from inspect import isclass
from typing import Any, Protocol


class DetectorPlugin(Protocol):
    name: str

    def detect(self, case: dict[str, Any], project_profile: dict[str, Any]) -> list[dict[str, Any]]: ...


GROUPS = (
    "usiar.detectors", "usiar.project_indexers", "usiar.knowledge_retrievers",
    "usiar.experiment_runners", "usiar.verifiers",
)


class PluginRegistry:
    def __init__(self) -> None:
        self.plugins: dict[str, list[Any]] = {group: [] for group in GROUPS}
        self.errors: list[str] = []

    def discover(self) -> "PluginRegistry":
        discovered = entry_points()
        for group in GROUPS:
            for item in discovered.select(group=group):
                try:
                    factory = item.load()
                    plugin = factory() if isclass(factory) or (callable(factory) and not hasattr(factory, "detect")) else factory
                    self.plugins[group].append(plugin)
                except Exception as exc:
                    self.errors.append(f"{group}:{item.name}:{type(exc).__name__}")
        return self

    def names(self) -> dict[str, list[str]]:
        return {
            group: [str(getattr(plugin, "name", plugin.__class__.__name__)) for plugin in plugins]
            for group, plugins in self.plugins.items()
        }

    def run_detectors(self, case: dict[str, Any], project_profile: dict[str, Any]) -> tuple[list[dict[str, Any]], list[str]]:
        observations: list[dict[str, Any]] = []
        errors = list(self.errors)
        for plugin in self.plugins["usiar.detectors"]:
            name = str(getattr(plugin, "name", plugin.__class__.__name__))
            try:
                result = plugin.detect(case, project_profile)
                if not isinstance(result, list):
                    raise TypeError("detector must return a list")
                for item in result:
                    if isinstance(item, dict) and isinstance(item.get("description"), str):
                        observations.append({**item, "source": item.get("source", name)})
            except Exception as exc:
                errors.append(f"detector:{name}:{type(exc).__name__}")
        return observations, errors
