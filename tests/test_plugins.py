import unittest
from unittest.mock import patch

from usiar.plugins import PluginRegistry
from usiar.adapters.sarif import SarifDetector


class ExampleDetector:
    name = "example"

    def detect(self, case, profile):
        return [{"description": "detected behavior"}]


class PluginTests(unittest.TestCase):
    def test_detector_class_is_instantiated(self):
        class Item:
            name = "example"

            def load(self):
                return ExampleDetector

        class Entries:
            def select(self, group):
                return [Item()] if group == "usiar.detectors" else []

        with patch("usiar.plugins.entry_points", return_value=Entries()):
            registry = PluginRegistry().discover()
        observations, errors = registry.run_detectors({}, {})
        self.assertEqual(errors, [])
        self.assertEqual(observations[0]["source"], "example")
        self.assertEqual(observations[0]["description"], "detected behavior")


    def test_builtin_sarif_adapter_is_registered_as_entry_point(self):
        registry = PluginRegistry().discover()
        self.assertIn("SARIF 2.1.0 import", registry.names()["usiar.detectors"])

    def test_sarif_report_is_imported_as_untrusted_evidence(self):
        import json
        import os
        import tempfile
        from pathlib import Path
        report = {
            "version": "2.1.0",
            "runs": [{
                "tool": {"driver": {"name": "example-scanner", "version": "1.2", "rules": [{"id": "RULE-1", "shortDescription": {"text": "Example rule"}}]}},
                "results": [{"ruleId": "RULE-1", "level": "error", "message": {"text": "unsafe flow"}, "locations": [{"physicalLocation": {"artifactLocation": {"uri": "src/app.py"}, "region": {"startLine": 12}}}]}]
            }]
        }
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "report.sarif").write_text(json.dumps(report))
            with patch.dict(os.environ, {"USIAR_SARIF_FILES": "report.sarif"}):
                findings = SarifDetector().detect({}, {"root": str(root)})
        self.assertEqual(len(findings), 1)
        self.assertIn("RULE-1", findings[0]["description"])
        self.assertEqual(findings[0]["component"], "src/app.py")
        self.assertEqual(findings[0]["event_type"], "static-analysis-finding")

    def test_sarif_report_path_cannot_escape_project(self):
        import json
        import os
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "project"
            root.mkdir()
            secret = Path(tmp) / "report.sarif"
            secret.write_text(json.dumps({"version": "2.1.0", "runs": []}))
            with patch.dict(os.environ, {"USIAR_SARIF_FILES": "../report.sarif"}):
                with self.assertRaises(ValueError):
                    SarifDetector().detect({}, {"root": str(root)})


if __name__ == "__main__":
    unittest.main()
