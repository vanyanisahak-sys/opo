import unittest
from unittest.mock import patch

from usiar.plugins import PluginRegistry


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


if __name__ == "__main__":
    unittest.main()
