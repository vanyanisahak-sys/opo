"""Conservative, language-agnostic project profiler."""
from __future__ import annotations

import hashlib
import os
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
