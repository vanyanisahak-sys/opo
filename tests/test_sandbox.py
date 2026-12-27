import io
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from usiar.sandbox import DockerSandbox


class SandboxPolicyTests(unittest.TestCase):
    IMAGE = "python:3.13-slim@sha256:" + "a" * 64

    def test_requires_digest_pinned_image(self):
        with self.assertRaises(ValueError):
            DockerSandbox("python:3.13-slim")

    def test_rejects_invalid_memory(self):
        with self.assertRaises(ValueError):
            DockerSandbox(self.IMAGE, memory="unlimited")

    def test_rejects_shell_string_as_argv(self):
        sandbox = DockerSandbox(self.IMAGE)
        with self.assertRaises(ValueError):
            sandbox.run(".", "echo hello")

    def test_timeout_force_removes_daemon_container(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "README.md").write_text("sandbox fixture\n", encoding="utf-8")
            process = MagicMock()
            process.stdout = io.BytesIO(b"")
            process.stderr = io.BytesIO(b"")
            process.wait.side_effect = [
                subprocess.TimeoutExpired(["docker", "run"], 1),
                -9,
            ]
            cleanup_result = subprocess.CompletedProcess(
                ["docker", "rm", "--force", "usiar-sandbox-test"],
                0,
                b"removed",
                b"",
            )
            with (
                patch("usiar.sandbox.shutil.which", return_value="/usr/bin/docker"),
                patch("usiar.sandbox.subprocess.Popen", return_value=process) as popen,
                patch("usiar.sandbox.subprocess.run", return_value=cleanup_result) as cleanup,
            ):
                result = DockerSandbox(self.IMAGE, timeout_seconds=1).run(tmp, ["pytest", "-q"])

            self.assertEqual(result.status, "timeout")
            self.assertIn("force-removed", result.note)
            cleanup.assert_called_once()
            cleanup_argv = cleanup.call_args.args[0]
            self.assertEqual(cleanup_argv[:3], ["/usr/bin/docker", "rm", "--force"])
            self.assertRegex(cleanup_argv[3], r"^usiar-sandbox-[0-9a-f]{32}$")
            run_argv = popen.call_args.args[0]
            self.assertIn("--name", run_argv)
            self.assertEqual(run_argv[run_argv.index("--name") + 1], cleanup_argv[3])
            self.assertEqual(process.wait.call_count, 2)


if __name__ == "__main__":
    unittest.main()
