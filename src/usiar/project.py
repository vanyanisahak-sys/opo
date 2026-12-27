"""Conservative, language-agnostic project profiler."""
from __future__ import annotations

import hashlib
import os
import re
from collections import Counter
from pathlib import Path
from typing import Iterable

from .contracts import ProjectProfile

IGNORE_DIRS = {
    ".git", ".hg", ".svn", "node_modules", "vendor", "dist", "build",
    "target", ".venv", "venv", "__pycache__", ".idea", ".next", ".turbo",
    "coverage", "site-packages", ".usiar", ".tox", "out", ".cache", ".pytest_cache",
    ".ssh", ".aws", ".azure", ".kube", ".gnupg", ".docker", ".config", ".local",
}
SENSITIVE_NAMES = {
    ".env", ".env.local", ".env.production", "id_rsa", "id_ed25519",
    "credentials.json", "secrets.json", "service-account.json", ".npmrc", ".pypirc",
    ".netrc", ".git-credentials", ".terraformrc", "terraform.rc", "auth.json",
}
EXTENSIONS = {
    ".py": "Python", ".pyi": "Python", ".js": "JavaScript", ".jsx": "JavaScript",
    ".mjs": "JavaScript", ".cjs": "JavaScript", ".ts": "TypeScript",
    ".tsx": "TypeScript", ".java": "Java", ".kt": "Kotlin", ".kts": "Kotlin",
    ".go": "Go", ".rs": "Rust", ".c": "C", ".h": "C/C++", ".cc": "C++",
    ".cpp": "C++", ".hpp": "C++", ".cs": "C#", ".php": "PHP", ".rb": "Ruby",
    ".swift": "Swift", ".scala": "Scala", ".sh": "Shell", ".sql": "SQL",
    ".vue": "Vue", ".svelte": "Svelte", ".ex": "Elixir", ".exs": "Elixir",
    ".erl": "Erlang", ".hrl": "Erlang", ".clj": "Clojure", ".hs": "Haskell",
    ".lua": "Lua", ".dart": "Dart", ".r": "R", ".jl": "Julia", ".zig": "Zig",
    ".sol": "Solidity", ".tf": "Terraform", ".yaml": "YAML", ".yml": "YAML",
}
MANIFESTS = {
    "pyproject.toml", "requirements.txt", "Pipfile", "poetry.lock", "uv.lock",
    "package.json", "pnpm-lock.yaml", "yarn.lock", "package-lock.json", "Cargo.toml",
    "Cargo.lock", "go.mod", "go.sum", "pom.xml", "build.gradle", "build.gradle.kts",
    "Gemfile", "Gemfile.lock", "composer.json", "composer.lock", "mix.exs",
    "Package.swift", "Dockerfile", "docker-compose.yml", "compose.yml", "Makefile",
    "justfile", "deno.json", "bun.lockb", "bun.lock",
}
ENTRYPOINTS = {"main.py", "app.py", "main.ts", "main.js", "index.ts", "index.js", "server.py", "manage.py", "main.go", "main.rs", "Program.cs"}


def _is_manifest(name: str) -> bool:
    return name in MANIFESTS or name.endswith((".csproj", ".sln"))


def iter_project_files(root: Path, max_files: int = 100_000) -> Iterable[Path]:
    count = 0
    for current, dirs, files in os.walk(root, followlinks=False):
        dirs[:] = sorted(d for d in dirs if d not in IGNORE_DIRS)
        for name in sorted(files):
            if name in SENSITIVE_NAMES or name == ".env" or name.startswith(".env.") or name.endswith((".pem", ".key", ".p12", ".pfx")):
                continue
            path = Path(current) / name
            try:
                if path.is_symlink() or not path.is_file():
                    continue
                if path.stat().st_size > 8 * 1024 * 1024:
                    continue
            except OSError:
                continue
            yield path
            count += 1
            if count >= max_files:
                return


def profile_project(root: str | Path) -> ProjectProfile:
    base = Path(root).expanduser().resolve(strict=True)
    if not base.is_dir():
        raise ValueError(f"project root is not a directory: {base}")
    language_counts: dict[str, int] = {}
    manifests: list[str] = []
    entrypoints: list[str] = []
    total_bytes = 0
    digest = hashlib.sha256()
    file_count = 0
    warnings: list[str] = []
    for path in iter_project_files(base):
        rel = path.relative_to(base).as_posix()
        try:
            stat = path.stat()
            size = stat.st_size
        except OSError:
            warnings.append(f"could not stat {rel}")
            continue
        file_count += 1
        total_bytes += size
        ext = path.suffix.lower()
        if ext in EXTENSIONS:
            lang = EXTENSIONS[ext]
            language_counts[lang] = language_counts.get(lang, 0) + 1
        if _is_manifest(path.name):
            manifests.append(rel)
        if path.name in ENTRYPOINTS:
            entrypoints.append(rel)
        # Metadata fingerprint only; source contents are intentionally not read.
        digest.update(rel.encode("utf-8", "replace"))
        digest.update(f"{size}:{stat.st_mtime_ns}".encode())
    if file_count >= 100_000:
        warnings.append("file scan reached the 100,000-file safety limit")
    if not file_count:
        warnings.append("no eligible source/configuration files were found")
    tools = []
    for marker, tool in ((".github/workflows", "GitHub Actions"), ("Dockerfile", "Docker"), (".gitlab-ci.yml", "GitLab CI"), ("Jenkinsfile", "Jenkins"), ("Makefile", "Make")):
        if (base / marker).exists():
            tools.append(tool)
    return ProjectProfile(
        root=str(base), languages=dict(sorted(language_counts.items())),
        manifests=sorted(manifests), file_count=file_count, total_bytes=total_bytes,
        entrypoints=sorted(entrypoints), detected_tools=tools,
        structural_facts=[f"{len(language_counts)} detected language families", f"{len(manifests)} dependency/build manifests"],
        fingerprint=digest.hexdigest(), warnings=warnings,
    )


# Text/source context is opt-in at the research-engine boundary. These limits
# bound prompt exposure and prevent a single repository from dominating a run.
CONTEXT_EXTENSIONS = set(EXTENSIONS) | {
    ".md", ".rst", ".txt", ".json", ".toml", ".ini", ".cfg", ".xml",
    ".properties", ".gradle", ".proto", ".graphql", ".gql", ".html", ".css",
}
SECRET_QUOTED_ASSIGNMENT = re.compile(
    r'''(?i)(["']?[A-Z0-9_]*(?:API[_-]?KEY|SECRET|TOKEN|PASSWORD|PASSWD|CREDENTIAL)[A-Z0-9_]*["']?\s*[:=]\s*)(["'])(.*?)(\2)'''
)
SECRET_BARE_ASSIGNMENT = re.compile(
    r"(?i)(\b[A-Z0-9_]*(?:API[_-]?KEY|SECRET|TOKEN|PASSWORD|PASSWD|CREDENTIAL)[A-Z0-9_]*\b\s*[:=]\s*)([A-Za-z0-9._~+/=-]{12,})"
)
BEARER_SECRET = re.compile(r"(?i)(\bBearer\s+)[A-Za-z0-9._~+/=-]{20,}")
GITHUB_TOKEN = re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b")
AWS_ACCESS_KEY = re.compile(r"\bAKIA[0-9A-Z]{16}\b")
PRIVATE_KEY_BLOCK = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S)
TOKEN_WORDS = re.compile(r"[A-Za-z][A-Za-z0-9]{2,}")


def redact_secrets(text: str) -> str:
    """Best-effort redaction for common literals; not a replacement for secret scanning."""
    text = PRIVATE_KEY_BLOCK.sub("[REDACTED_PRIVATE_KEY]", text)
    text = SECRET_QUOTED_ASSIGNMENT.sub(lambda m: f"{m.group(1)}{m.group(2)}[REDACTED]{m.group(4)}", text)
    text = SECRET_BARE_ASSIGNMENT.sub(r"\1[REDACTED]", text)
    text = BEARER_SECRET.sub(r"\1[REDACTED]", text)
    text = GITHUB_TOKEN.sub("[REDACTED_GITHUB_TOKEN]", text)
    return AWS_ACCESS_KEY.sub("[REDACTED_AWS_ACCESS_KEY]", text)


def collect_relevant_context(
    root: str | Path,
    query: str,
    *,
    max_files: int = 20,
    max_file_bytes: int = 18_000,
    max_total_bytes: int = 100_000,
    scan_limit: int = 100_000,
) -> list[dict[str, object]]:
    """Return bounded, ranked text excerpts; skip secrets, binaries and symlinks.

    This reads repository text and should only be called when the caller has
    explicitly approved sending the selected context to its configured model.
    It is a retrieval aid, not a complete semantic index.
    """
    if min(max_files, max_file_bytes, max_total_bytes, scan_limit) <= 0:
        raise ValueError("context limits must be positive integers")
    base = Path(root).expanduser().resolve(strict=True)
    if not base.is_dir():
        raise ValueError(f"project root is not a directory: {base}")
    terms = [t.lower() for t in TOKEN_WORDS.findall(query)]
    query_counts = Counter(terms)
    candidates: list[tuple[float, str, str, bool]] = []
    scanned = 0
    for path in iter_project_files(base, max_files=scan_limit):
        scanned += 1
        if path.suffix.lower() not in CONTEXT_EXTENSIONS and path.name not in {"Dockerfile", "Makefile", "Jenkinsfile"}:
            continue
        try:
            size = path.stat().st_size
            if size == 0:
                continue
            raw = path.read_bytes()[: max_file_bytes + 1]
        except OSError:
            continue
        if b"\x00" in raw[:4096]:
            continue
        truncated = size > max_file_bytes or len(raw) > max_file_bytes
        raw = raw[:max_file_bytes]
        try:
            content = raw.decode("utf-8")
        except UnicodeDecodeError:
            content = raw.decode("utf-8", errors="replace")
        rel = path.relative_to(base).as_posix()
        path_tokens = [t.lower() for t in TOKEN_WORDS.findall(rel)]
        content_tokens = [t.lower() for t in TOKEN_WORDS.findall(content)]
        content_counts = Counter(content_tokens)
        path_counts = Counter(path_tokens)
        score = sum(min(count, 3) for term, count in query_counts.items() if term in path_counts) * 3.0
        score += sum(min(count, 5) for term, count in query_counts.items() if term in content_counts)
        if path.name.lower() in {"readme.md", "architecture.md", "pyproject.toml", "package.json", "cargo.toml", "go.mod"}:
            score += 0.5
        if query_counts and score <= 0:
            continue
        content = redact_secrets(content)
        candidates.append((score, rel, content, truncated))
    candidates.sort(key=lambda item: (item[0], item[1]), reverse=True)
    selected: list[dict[str, object]] = []
    used = 0
    for score, rel, content, truncated in candidates:
        encoded = content.encode("utf-8")
        if used + len(encoded) > max_total_bytes:
            continue
        selected.append({
            "path": rel,
            "content": content,
            "relevance_score": round(score, 3),
            "truncated": truncated,
            "content_sha256": hashlib.sha256(encoded).hexdigest(),
            "trust_boundary": "untrusted_repository_content",
        })
        used += len(encoded)
        if len(selected) >= max_files or used >= max_total_bytes:
            break
    if scanned >= scan_limit and selected:
        selected[0]["scan_limit_reached"] = True
    return selected
