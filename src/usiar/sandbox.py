"""Opt-in Docker test execution in a disposable, network-isolated copy."""
from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence


@dataclass(slots=True)
class SandboxResult:
    status: str
    exit_code: int | None
    stdout: str
    stderr: str
    duration_seconds: float
    command: list[str]
    note: str


class DockerSandbox:
    def __init__(self, image: str, timeout_seconds: int = 300, memory: str = "2g", cpus: str = "2"):
        if not image or image.startswith("-") or not re.fullmatch(r"[A-Za-z0-9./:_@-]+", image) or not re.search(r"@sha256:[a-fA-F0-9]{64}$", image):
            raise ValueError("use a valid digest-pinned Docker image reference (name@sha256:...)")
        if not re.fullmatch(r"[1-9][0-9]*[kKmMgG]", memory):
            raise ValueError("memory must be a positive Docker size such as 2g")
        try:
            if not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", cpus) or float(cpus) <= 0:
                raise ValueError
        except ValueError as exc:
            raise ValueError("cpus must be a positive number") from exc
        self.image = image
        self.timeout_seconds = max(1, min(timeout_seconds, 3600))
        self.memory = memory
        self.cpus = cpus

    def run(self, project_root: str | Path, command: Sequence[str]) -> SandboxResult:
        if isinstance(command, (str, bytes)) or not command or any(not isinstance(part, str) or "\x00" in part for part in command):
            raise ValueError("command must be a non-empty argv sequence")
        docker = shutil.which("docker")
        if not docker:
            return SandboxResult("unavailable", None, "", "Docker executable not found", 0.0, list(command), "No local fallback is attempted.")
        source = Path(project_root).resolve(strict=True)
        if not source.is_dir():
            raise ValueError("project_root must be a directory")
        started = time.monotonic()
        with tempfile.TemporaryDirectory(prefix="usiar-sandbox-") as tmp:
            workspace = Path(tmp) / "workspace"

            def ignore_symlinks(directory: str, names: list[str]) -> set[str]:
                return {name for name in names if (Path(directory) / name).is_symlink()}

            ignored = shutil.ignore_patterns(
                ".git", ".env", ".env.*", ".ssh", ".aws", ".azure", ".kube", ".gnupg", ".docker", ".config", ".local",
                ".npmrc", ".pypirc", ".netrc", ".git-credentials", "auth.json", "*.pem", "*.key", "id_rsa", "id_ed25519",
                "node_modules", ".venv", "venv", "__pycache__", ".usiar",
            )
            shutil.copytree(source, workspace, symlinks=False, ignore=lambda directory, names: ignore_symlinks(directory, names) | ignored(directory, names))
            for item in workspace.rglob("*"):
                if not item.is_symlink():
                    try:
                        mode = item.stat().st_mode
                        item.chmod(0o777 if item.is_dir() else (mode & 0o777) | 0o222)
                    except OSError:
                        pass
            workspace.chmod(0o777)
            argv = [
                docker, "run", "--rm", "--network=none", "--read-only", "--user=65532:65532", "--env=HOME=/tmp",
                "--cap-drop=ALL", "--security-opt=no-new-privileges", "--pull=never",
                f"--memory={self.memory}", f"--cpus={self.cpus}", "--pids-limit=256",
                "--tmpfs", "/tmp:rw,nosuid,nodev,size=128m", "-v", f"{workspace}:/workspace:rw",
                "-w", "/workspace", self.image, *command,
            ]
            try:
                result = subprocess.run(argv, capture_output=True, text=True, timeout=self.timeout_seconds, check=False)
                status = "passed" if result.returncode == 0 else "failed"
                return SandboxResult(status, result.returncode, result.stdout[-20000:], result.stderr[-20000:], time.monotonic() - started, list(command), "Executed in disposable Docker container with networking disabled; host source was not modified.")
            except subprocess.TimeoutExpired as exc:
                stdout = exc.stdout.decode(errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
                stderr = exc.stderr.decode(errors="replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
                return SandboxResult("timeout", None, stdout[-20000:], stderr[-20000:], time.monotonic() - started, list(command), "Container command exceeded the time limit.")
            except OSError as exc:
                return SandboxResult("error", None, "", type(exc).__name__, time.monotonic() - started, list(command), "Docker invocation failed.")
