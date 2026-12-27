import tempfile
import unittest
from pathlib import Path

from usiar.project import collect_relevant_context, profile_project, redact_secrets


class ProjectProfilerTests(unittest.TestCase):
    def test_redacts_common_secret_literals(self):
        value = redact_secrets('API_TOKEN="abcdefghijklmno12345"\nAuthorization: Bearer abcdefghijklmnopqrstuvwxyz123456\nACCESS_TOKEN=unquoted_secret_value_12345\n{"password": "json-secret-value-123456"}\n')
        self.assertNotIn("abcdefghijklmno12345", value)
        self.assertNotIn("abcdefghijklmnopqrstuvwxyz123456", value)
        self.assertNotIn("unquoted_secret_value_12345", value)
        self.assertNotIn("json-secret-value-123456", value)

    def test_context_is_ranked_bounded_and_secret_filtered(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "user_service.py").write_text('API_KEY="abcdefghijklmno12345"\ndef update_user(): return True\n')
            (root / "other.py").write_text("def unrelated(): return 1\n")
            context = collect_relevant_context(root, "user service update")
            self.assertTrue(context)
            self.assertEqual(context[0]["path"], "user_service.py")
            self.assertNotIn("abcdefghijklmno12345", context[0]["content"])
            self.assertEqual(context[0]["trust_boundary"], "untrusted_repository_content")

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
