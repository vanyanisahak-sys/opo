"""Safe-path validation and application of unified diffs in disposable copies."""
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path, PurePosixPath

DIFF_HEADER = re.compile(r"^diff --git a/(.+) b/(.+)$")
FILE_HEADER = re.compile(r"^(?:---|\+\+)\s+(.+)$")
MAX_PATCH_BYTES = 1_000_000
MAX_PATCH_FILES = 50
BLOCKED_NAMES = {
    ".env", ".env.local", ".env.production", ".npmrc", ".pypirc", ".netrc",
    ".git-credentials", "credentials.json", "secrets.json", "service-account.json",
    "id_rsa", "id_ed25519", "auth.json", "authorized_keys", "known_hosts",
    ".ssh", ".aws", ".azure", ".kube", ".gnupg", ".docker",
}


def _safe_patch_path(raw: str) -> str | None:
    path = raw.split("\t", 1)[0].strip().strip('"')
    if path == "/dev/null":
        return None
    if path.startswith(("a/", "b/")):
        path = path[2:]
    if not path or path.startswith(("/", "\\")) or "\\" in path or "\x00" in path:
        raise ValueError("patch contains an absolute or malformed path")
    if re.match(r"^[A-Za-z]:", path):
        raise ValueError("patch contains a drive-qualified path")
    parsed = PurePosixPath(path)
    if any(part in {"..", ".git"} for part in parsed.parts) or not parsed.parts:
        raise ValueError("patch attempts to modify a path outside the project or Git metadata")
    if any(part.lower() in BLOCKED_NAMES or part.lower().startswith(".env.") for part in parsed.parts):
        raise ValueError("patch attempts to modify a protected credential path")
    if path.lower().endswith((".pem", ".key", ".p12", ".pfx")):
        raise ValueError("patch attempts to modify a private-key or certificate file")
    return parsed.as_posix()


def validate_unified_patch(patch_text: str) -> list[str]:
    """Validate bounded text diff structure and reject unsafe target paths."""
    if not isinstance(patch_text, str) or not patch_text.strip():
        raise ValueError("patch must be a non-empty unified diff string")
    if len(patch_text.encode("utf-8")) > MAX_PATCH_BYTES:
        raise ValueError("patch exceeds the 1 MB size limit")
    if "GIT binary patch" in patch_text or "Binary files " in patch_text:
        raise ValueError("binary patches are not supported")
    if re.search(r"^(?:old mode|new mode|new file mode|deleted file mode)\s", patch_text, re.M):
        raise ValueError("file mode changes, including symlink creation, are not supported")
    files: list[str] = []
    for line in patch_text.splitlines():
        match = DIFF_HEADER.match(line)
        if match:
            for raw in match.groups():
                path = _safe_patch_path(raw)
                if path and path not in files:
                    files.append(path)
            continue
        match = FILE_HEADER.match(line)
        if match:
            path = _safe_patch_path(match.group(1))
            if path and path not in files:
                files.append(path)
    if not files:
        raise ValueError("patch does not contain recognized file headers")
    if len(files) > MAX_PATCH_FILES:
        raise ValueError(f"patch modifies more than {MAX_PATCH_FILES} files")
    return files


def apply_unified_patch(project_root: str | Path, patch_text: str) -> list[str]:
    """Apply a validated patch using git apply; caller must pass a disposable tree."""
    files = validate_unified_patch(patch_text)
    git = shutil.which("git")
    if not git:
        raise RuntimeError("git executable is required to apply a patch")
    root = Path(project_root).resolve(strict=True)
    if not root.is_dir():
        raise ValueError("project_root must be a directory")
    raw = patch_text.encode("utf-8")
    check = subprocess.run(
        [git, "apply", "--check", "--whitespace=error"], cwd=root,
        input=raw, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=15, check=False,
    )
    if check.returncode != 0:
        raise ValueError("git apply rejected the patch during preflight")
    applied = subprocess.run(
        [git, "apply", "--whitespace=error"], cwd=root,
        input=raw, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=15, check=False,
    )
    if applied.returncode != 0:
        raise ValueError("git apply failed after successful preflight")
    return files
