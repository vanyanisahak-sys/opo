import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from pin_chart_image_digest import pin_image_digest  # noqa: E402


class ChartDigestTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.chart = Path(self.tmp.name) / "chart"
        self.chart.mkdir()
        self.values = self.chart / "values.yaml"

    def tearDown(self):
        self.tmp.cleanup()

    def test_pins_exact_oci_digest_and_preserves_comment(self):
        self.values.write_text('image:\n  tag: "main"\n  digest: "" # immutable release digest\n', encoding="utf-8")
        digest = "sha256:" + "a" * 64
        result = pin_image_digest(self.chart, digest)
        self.assertEqual(result, self.values)
        self.assertIn(f'digest: "{digest}" # immutable release digest', self.values.read_text(encoding="utf-8"))

    def test_invalid_digest_does_not_mutate_values(self):
        original = 'image:\n  digest: ""\n'
        self.values.write_text(original, encoding="utf-8")
        with self.assertRaises(ValueError):
            pin_image_digest(self.chart, "sha256:bad")
        self.assertEqual(self.values.read_text(encoding="utf-8"), original)

    def test_missing_or_duplicate_placeholder_is_rejected(self):
        self.values.write_text('image:\n  digest: "sha256:' + "a" * 64 + '"\n', encoding="utf-8")
        with self.assertRaises(ValueError):
            pin_image_digest(self.chart, "sha256:" + "b" * 64)
        self.values.write_text('image:\n  digest: ""\n  nested:\n    digest: ""\n', encoding="utf-8")
        with self.assertRaises(ValueError):
            pin_image_digest(self.chart, "sha256:" + "b" * 64)


if __name__ == "__main__":
    unittest.main()
