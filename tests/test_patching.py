import tempfile
import unittest
from pathlib import Path

from usiar.patching import apply_unified_patch, validate_unified_patch
from usiar.sandbox import DockerSandbox

VALID_PATCH = """diff --git a/app.py b/app.py
--- a/app.py
+++ b/app.py
@@ -1 +1 @@
-print('old')
+print('new')
"""


class PatchSafetyTests(unittest.TestCase):
    def test_validates_and_applies_patch_to_supplied_tree(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "app.py").write_text("print('old')\n")
            files = validate_unified_patch(VALID_PATCH)
            self.assertEqual(files, ["app.py"])
            self.assertEqual(apply_unified_patch(root, VALID_PATCH), ["app.py"])
            self.assertEqual((root / "app.py").read_text(), "print('new')\n")

    def test_rejects_parent_traversal(self):
        patch = """diff --git a/../outside b/../outside
--- a/../outside
+++ b/../outside
@@ -1 +1 @@
-old
+new
"""
        with self.assertRaises(ValueError):
            validate_unified_patch(patch)

    def test_rejects_credential_paths_and_mode_changes(self):
        patch = """diff --git a/.env b/.env
--- a/.env
+++ b/.env
@@ -1 +1 @@
-A=1
+B=2
"""
        with self.assertRaises(ValueError):
            validate_unified_patch(patch)
        symlink_patch = """diff --git a/link b/link
new file mode 120000
--- /dev/null
+++ b/link
@@ -0,0 +1 @@
+../../outside
"""
        with self.assertRaises(ValueError):
            validate_unified_patch(symlink_patch)

    def test_rejects_private_key_file_targets(self):
        patch = """diff --git a/cert/private.key b/cert/private.key
--- a/cert/private.key
+++ b/cert/private.key
@@ -1 +1 @@
-old
+new
"""
        with self.assertRaises(ValueError):
            validate_unified_patch(patch)

    def test_sandbox_rejects_bad_patch_before_docker(self):
        sandbox = DockerSandbox("python:3.13-slim@sha256:" + "a" * 64)
        result = sandbox.run(".", ["python", "-V"], "not a valid patch")
        self.assertEqual(result.status, "patch_rejected")


if __name__ == "__main__":
    unittest.main()
