import tempfile
import unittest
from pathlib import Path

from usiar.project import profile_project


class ProjectProfilerTests(unittest.TestCase):
    def test_detects_languages_and_excludes_secrets_and_vendor(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "main.py").write_text("print('hi')")
            (root / "app.ts").write_text("export const x = 1")
            (root / ".env").write_text("TOKEN=secret")
            (root / ".github" / "workflows").mkdir(parents=True)
            (root / ".github" / "workflows" / "ci.yml").write_text("name: ci")
            (root / "node_modules").mkdir()
            (root / "node_modules" / "vendor.js").write_text("bad")
            (root / ".aws").mkdir()
            (root / ".aws" / "credentials").write_text("secret")
            profile = profile_project(root)
            self.assertEqual(profile.file_count, 3)
            self.assertEqual(profile.languages["Python"], 1)
            self.assertEqual(profile.languages["TypeScript"], 1)
            self.assertIn("GitHub Actions", profile.detected_tools)
            self.assertTrue(profile.fingerprint)


if __name__ == "__main__":
    unittest.main()
