import unittest

from usiar.sandbox import DockerSandbox


class SandboxPolicyTests(unittest.TestCase):
    def test_requires_digest_pinned_image(self):
        with self.assertRaises(ValueError):
            DockerSandbox("python:3.13-slim")

    def test_rejects_invalid_memory(self):
        with self.assertRaises(ValueError):
            DockerSandbox("python:3.13-slim@sha256:" + "a" * 64, memory="unlimited")

    def test_rejects_shell_string_as_argv(self):
        sandbox = DockerSandbox("python:3.13-slim@sha256:" + "a" * 64)
        with self.assertRaises(ValueError):
            sandbox.run(".", "echo hello")


if __name__ == "__main__":
    unittest.main()
