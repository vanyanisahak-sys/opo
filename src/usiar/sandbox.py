"""Opt-in Docker test execution in a disposable, network-isolated copy."""
from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Sequence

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


def _force_remove_container(docker: str, container_name: str) -> str | None:
    """Ask the Docker daemon to stop and remove a timed-out workload."""
    try:
        cleanup = subprocess.run(
            [docker, "rm", "--force", container_name],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=15,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return f"Could not confirm sandbox container cleanup ({type(exc).__name__}); inspect the Docker host."
    if cleanup.returncode == 0:
        return "The timed-out container was force-removed."
    detail = (cleanup.stderr or cleanup.stdout).decode(errors="replace").strip()
    if "No such container" in detail:
        return "Docker reports no container with that name."
    suffix = f": {detail[:240]}" if detail else ""
    return f"WARNING: Docker did not confirm sandbox container removal{suffix}"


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

    def run(
        self,
        project_root: str | Path,
        command: Sequence[str],
        patch_text: str | None = None,
        cancel_check: Callable[[], bool] | None = None,
    ) -> SandboxResult:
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
            container_name = f"usiar-sandbox-{uuid.uuid4().hex}"
            argv = [
                docker, "run", "--rm", "--name", container_name, "--label", "usiar.managed=true",
                "--network=none", "--read-only", "--user=65532:65532", "--env=HOME=/tmp",
                "--cap-drop=ALL", "--security-opt=no-new-privileges", "--pull=never",
                f"--memory={self.memory}", f"--cpus={self.cpus}", "--pids-limit=256",
                "--tmpfs", "/tmp:rw,nosuid,nodev,size=128m", "-v", f"{workspace}:/workspace:rw",
                "-w", "/workspace", self.image, *command,
            ]
            try:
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
                cleanup_note = None
                status = None
                return_code = None
                # The execution timeout covers the actual container run, not workspace copying or patch preparation.
                deadline = time.monotonic() + self.timeout_seconds

                def stop_container() -> str:
                    # First remove an already-created container. If Docker is still
                    # processing the run request, this may race with container creation.
                    first_cleanup = _force_remove_container(docker, container_name)
                    try:
                        process.wait(timeout=15)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()
                    # Reconcile after the client can no longer create/start a container.
                    final_cleanup = _force_remove_container(docker, container_name)
                    return (
                        f"Initial cleanup: {first_cleanup or 'not confirmed'} "
                        f"Final daemon check after Docker client exit: {final_cleanup or 'not confirmed'}"
                    )

                try:
                    while True:
                        if cancel_check is not None and cancel_check():
                            cleanup_note = stop_container()
                            status = "cancelled"
                            break
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            cleanup_note = stop_container()
                            status = "timeout"
                            break
                        try:
                            return_code = process.wait(timeout=min(1.0, remaining))
                            status = "passed" if return_code == 0 else "failed"
                            break
                        except subprocess.TimeoutExpired:
                            # A timeout from the final <=1s poll consumes the
                            # remaining command budget even when the test clock
                            # is mocked and does not advance.
                            if remaining <= 1.0:
                                cleanup_note = stop_container()
                                status = "timeout"
                                break
                            continue
                except BaseException:
                    _force_remove_container(docker, container_name)
                    process.kill()
                    process.wait()
                    # The client may have been racing container creation when the
                    # first cleanup ran. Check once more after it is definitely stopped.
                    _force_remove_container(docker, container_name)
                    raise
                for reader in readers:
                    reader.join(timeout=2)
                stdout = tails["stdout"].decode(errors="replace")
                stderr = tails["stderr"].decode(errors="replace")
                note = "Executed in disposable Docker container with networking disabled; host source was not modified."
                if status == "timeout":
                    note = "Container command exceeded the time limit. " + (cleanup_note or "Docker cleanup was attempted; inspect the host if the daemon was unavailable.")
                elif status == "cancelled":
                    note = "Container command was cancelled on request. " + (cleanup_note or "Docker cleanup was attempted; inspect the host if the daemon was unavailable.")
                if patched_files:
                    note += f" Verified against disposable patch affecting {len(patched_files)} file(s)."
                return SandboxResult(status, return_code, stdout, stderr, time.monotonic() - started, list(command), note, bool(patched_files))
            except OSError as exc:
                return SandboxResult("error", None, "", type(exc).__name__, time.monotonic() - started, list(command), "Docker invocation failed.", bool(locals().get("patched_files", [])))
