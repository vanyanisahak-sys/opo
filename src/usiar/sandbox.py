"""Opt-in Docker test execution in a disposable, network-isolated copy."""
from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
import time
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from .patching import apply_unified_patch


@dataclass(slots=True)
class SandboxResult:
    status: str
    exit_code: int | None
    stdout: str
    stderr: str
    duration_seconds: float
    command: list[str]
    note: str
    patch_applied: bool = False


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

    def run(self, project_root: str | Path, command: Sequence[str], patch_text: str | None = None) -> SandboxResult:
        if isinstance(command, (str, bytes)) or not command or any(not isinstance(part, str) or "\x00" in part for part in command):
            raise ValueError("command must be a non-empty argv sequence")
        if patch_text is not None:
            try:
                from .patching import validate_unified_patch
                validate_unified_patch(patch_text)
            except ValueError as exc:
                return SandboxResult("patch_rejected", None, "", str(exc), 0.0, list(command), "Patch rejected before any test command was executed.")
        docker = shutil.which("docker")
        if not docker:
            return SandboxResult("unavailable", None, "", "Docker executable not found", 0.0, list(command), "No local fallback is attempted; the original project remains unchanged.")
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
            patched_files: list[str] = []
            if patch_text is not None:
                try:
                    patched_files = apply_unified_patch(workspace, patch_text)
                except (ValueError, RuntimeError, OSError, subprocess.SubprocessError) as exc:
                    return SandboxResult("patch_rejected", None, "", type(exc).__name__, time.monotonic() - started, list(command), "Patch could not be applied to the disposable copy; no test command was run.")
            argv = [
                docker, "run", "--rm", "--network=none", "--read-only", "--user=65532:65532", "--env=HOME=/tmp",
                "--cap-drop=ALL", "--security-opt=no-new-privileges", "--pull=never",
                f"--memory={self.memory}", f"--cpus={self.cpus}", "--pids-limit=256",
                "--tmpfs", "/tmp:rw,nosuid,nodev,size=128m", "-v", f"{workspace}:/workspace:rw",
                "-w", "/workspace", self.image, *command,
            ]
            try:
                # Drain output continuously while retaining only a bounded tail.
                process = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                tails = {"stdout": bytearray(), "stderr": bytearray()}

                def drain(name: str, stream) -> None:
                    while True:
                        chunk = stream.read(8192)
                        if not chunk:
                            break
                        tails[name].extend(chunk)
                        if len(tails[name]) > 20000:
                            del tails[name][:-20000]

                readers = [
                    threading.Thread(target=drain, args=("stdout", process.stdout), daemon=True),
                    threading.Thread(target=drain, args=("stderr", process.stderr), daemon=True),
                ]
                for reader in readers:
                    reader.start()
                try:
                    return_code = process.wait(timeout=self.timeout_seconds)
                    status = "passed" if return_code == 0 else "failed"
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
                    status = "timeout"
                    return_code = None
                for reader in readers:
                    reader.join(timeout=2)
                stdout = tails["stdout"].decode(errors="replace")
                stderr = tails["stderr"].decode(errors="replace")
                note = "Executed in disposable Docker container with networking disabled; host source was not modified."
                if status == "timeout":
                    note = "Container command exceeded the time limit; Docker CLI was terminated. Inspect the Docker host for any orphaned workload before reusing it."
                if patched_files:
                    note += f" Verified against disposable patch affecting {len(patched_files)} file(s)."
                return SandboxResult(status, return_code, stdout, stderr, time.monotonic() - started, list(command), note, bool(patched_files))
            except OSError as exc:
                return SandboxResult("error", None, "", type(exc).__name__, time.monotonic() - started, list(command), "Docker invocation failed.", bool(locals().get("patched_files", [])))
