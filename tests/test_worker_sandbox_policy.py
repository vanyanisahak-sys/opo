import unittest

from usiar.server.worker import PermanentJobError, _ensure_remote_sandbox_supported


class WorkerSandboxPolicyTests(unittest.TestCase):
    def test_normal_research_payload_is_allowed(self):
        _ensure_remote_sandbox_supported({"case": {"title": "Example"}})

    def test_remote_sandbox_request_fails_closed(self):
        with self.assertRaisesRegex(PermanentJobError, "remote_sandbox_runner_not_implemented"):
            _ensure_remote_sandbox_supported({
                "case": {"title": "Example"},
                "verification_image": "python:3.13-slim@sha256:" + "a" * 64,
                "verification_command": ["pytest", "-q"],
            })


if __name__ == "__main__":
    unittest.main()
