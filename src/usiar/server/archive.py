"""Safe extraction of untrusted project archives.

Only regular files and directories are accepted. Links and special files are
rejected, paths are normalized and bounded, and file permissions are reset.
"""
from __future__ import annotations

import hashlib
import tarfile
from pathlib import Path, PurePosixPath

from .config import Settings


class ArchiveRejected(ValueError):
    pass


def calculate_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def safe_extract_project(archive_path: Path, destination: Path, settings: Settings) -> tuple[int, int]:
    destination = destination.resolve()
    destination.mkdir(parents=True, exist_ok=True)
    try:
        archive = tarfile.open(archive_path, mode="r:gz")
    except (tarfile.TarError, OSError) as exc:
        raise ArchiveRejected("source archive is not a valid gzip-compressed tar") from exc

    file_count = 0
    unpacked_bytes = 0
    seen: set[str] = set()
    with archive:
        members = archive.getmembers()
        if len(members) > settings.archive_max_files:
            raise ArchiveRejected("source archive contains too many entries")
        validated: list[tuple[tarfile.TarInfo, Path]] = []
        for member in members:
            raw = member.name
            if not raw or "\x00" in raw or "\\" in raw:
                raise ArchiveRejected("archive contains a malformed path")
            posix = PurePosixPath(raw)
            if posix.is_absolute() or any(part in {"..", ".git"} for part in posix.parts):
                raise ArchiveRejected("archive contains an absolute or protected path")
            normalized = "/".join(part for part in posix.parts if part not in {"", "."})
            if not normalized:
                continue
            components = [part.lower() for part in PurePosixPath(normalized).parts]
            sensitive_names = {
                ".env", ".npmrc", ".pypirc", ".netrc", ".git-credentials",
                "id_rsa", "id_ed25519", "credentials.json", "secrets.json",
                "service-account.json", "auth.json",
            }
            sensitive_dirs = {".ssh", ".aws", ".azure", ".kube", ".gnupg", ".docker"}
            if any(part in sensitive_names or part.startswith(".env.") or part in sensitive_dirs for part in components):
                raise ArchiveRejected("archive contains a credential or private configuration path")
            if normalized.lower().endswith((".pem", ".key", ".p12", ".pfx")):
                raise ArchiveRejected("archive contains a private key or certificate file")
            if normalized in seen:
                raise ArchiveRejected("archive contains duplicate paths")
            seen.add(normalized)
            target = (destination / normalized).resolve()
            if not target.is_relative_to(destination):
                raise ArchiveRejected("archive path escapes extraction directory")
            if member.issym() or member.islnk() or member.isdev() or not (member.isdir() or member.isfile()):
                raise ArchiveRejected("archive links and special files are not allowed")
            if member.isfile():
                file_count += 1
                unpacked_bytes += member.size
                if member.size < 0 or unpacked_bytes > settings.archive_max_unpacked_bytes:
                    raise ArchiveRejected("archive exceeds the uncompressed size limit")
            validated.append((member, target))

        for member, target in validated:
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True, mode=0o755)
                target.chmod(0o755)
                continue
            target.parent.mkdir(parents=True, exist_ok=True, mode=0o755)
            source = archive.extractfile(member)
            if source is None:
                raise ArchiveRejected("archive file body is missing")
            # Exclusive create prevents a duplicate or pre-existing destination overwrite.
            with source, target.open("xb") as output:
                remaining = member.size
                while remaining:
                    chunk = source.read(min(1024 * 1024, remaining))
                    if not chunk:
                        raise ArchiveRejected("archive file is truncated")
                    output.write(chunk)
                    remaining -= len(chunk)
            target.chmod(0o644)
    return file_count, unpacked_bytes
