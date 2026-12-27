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

    def test_timeout_rechecks_daemon_after_docker_client_exit(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "README.md").write_text("sandbox fixture\n", encoding="utf-8")
            process = MagicMock()
            process.stdout = io.BytesIO(b"")
            process.stderr = io.BytesIO(b"")
            process.wait.side_effect = [
                subprocess.TimeoutExpired(["docker", "run"], 1),
                subprocess.TimeoutExpired(["docker", "run"], 15),
                -9,
            ]
            first_cleanup = subprocess.CompletedProcess(
                ["docker", "rm", "--force", "usiar-sandbox-test"],
                1,
                b"",
                b"Error: No such container: usiar-sandbox-test",
            )
            final_cleanup = subprocess.CompletedProcess(
                ["docker", "rm", "--force", "usiar-sandbox-test"],
                0,
                b"removed",
                b"",
            )
            with (
                patch("usiar.sandbox.shutil.which", return_value="/usr/bin/docker"),
                patch("usiar.sandbox.subprocess.Popen", return_value=process) as popen,
                patch("usiar.sandbox.subprocess.run", side_effect=[first_cleanup, final_cleanup]) as cleanup,
            ):
                result = DockerSandbox(self.IMAGE, timeout_seconds=1).run(tmp, ["pytest", "-q"])

            self.assertEqual(result.status, "timeout")
            self.assertIn("force-removed", result.note)
            self.assertEqual(cleanup.call_count, 2)
            first_name = cleanup.call_args_list[0].args[0][3]
            second_name = cleanup.call_args_list[1].args[0][3]
            self.assertRegex(first_name, r"^usiar-sandbox-[0-9a-f]{32}$")
            self.assertEqual(first_name, second_name)
            run_argv = popen.call_args.args[0]
            self.assertEqual(run_argv[run_argv.index("--name") + 1], first_name)
            process.kill.assert_called_once()
            self.assertEqual(process.wait.call_count, 3)


    def test_cancel_request_stops_running_container_and_rechecks_daemon(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "README.md").write_text("sandbox fixture\\n", encoding="utf-8")
            process = MagicMock()
            process.stdout = io.BytesIO(b"")
            process.stderr = io.BytesIO(b"")
            process.wait.side_effect = [
                subprocess.TimeoutExpired(["docker", "run"], 1),
                subprocess.TimeoutExpired(["docker", "run"], 15),
                -9,
            ]
            first_cleanup = subprocess.CompletedProcess(
                ["docker", "rm", "--force", "usiar-sandbox-test"],
                1,
                b"",
                b"Error: No such container: usiar-sandbox-test",
            )
            final_cleanup = subprocess.CompletedProcess(
                ["docker", "rm", "--force", "usiar-sandbox-test"],
                0,
                b"removed",
                b"",
            )
            checks = iter([False, True])
            with (
                patch("usiar.sandbox.shutil.which", return_value="/usr/bin/docker"),
                patch("usiar.sandbox.subprocess.Popen", return_value=process) as popen,
                patch("usiar.sandbox.subprocess.run", side_effect=[first_cleanup, final_cleanup]) as cleanup,
            ):
                result = DockerSandbox(self.IMAGE, timeout_seconds=30).run(
                    tmp, ["pytest", "-q"], cancel_check=lambda: next(checks)
                )

            self.assertEqual(result.status, "cancelled")
            self.assertIn("force-removed", result.note)
            self.assertEqual(cleanup.call_count, 2)
            container_name = popen.call_args.args[0][popen.call_args.args[0].index("--name") + 1]
            self.assertEqual(cleanup.call_args_list[0].args[0][3], container_name)
            self.assertEqual(cleanup.call_args_list[1].args[0][3], container_name)
            process.kill.assert_called_once()
            self.assertEqual(process.wait.call_count, 3)


if __name__ == "__main__":
    unittest.main()
