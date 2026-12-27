"""Command line interface."""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

from .engine import ResearchEngine, load_case
from .knowledge import KnowledgeStore
from .project import profile_project


def _print(value: object) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2, default=str))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="usiar", description="Evidence-first universal software problem research")
    sub = parser.add_subparsers(dest="command", required=True)
    profile = sub.add_parser("profile", help="profile a project without reading source contents")
    profile.add_argument("path")
    research = sub.add_parser("research", help="research a behavioral deviation case")
    research.add_argument("case")
    research.add_argument("--project", help="override project root from case JSON")
    research.add_argument("--db", default=".usiar/knowledge.sqlite3")
    research.add_argument("--include-source-context", action="store_true", help="allow bounded, redacted project excerpts to be sent to configured model roles")
    research.add_argument("--verify-image", help="opt in to patch testing with a digest-pinned local Docker image")
    research.add_argument("--test-argv-json", help='JSON argv array, e.g. ["pytest","-q"]; never interpreted by a shell')
    research.add_argument("--verify-timeout", type=int, default=300)
    research.add_argument("--verify-image", help="opt in to patch testing with a digest-pinned local Docker image")
    research.add_argument("--test-argv-json", help='JSON argv array, e.g. ["pytest","-q"]; never interpreted by a shell')
    research.add_argument("--verify-timeout", type=int, default=300)
    knowledge = sub.add_parser("knowledge", help="manage repair-pattern knowledge")
    ksub = knowledge.add_subparsers(dest="knowledge_command", required=True)
    add = ksub.add_parser("add")
    add.add_argument("pattern")
    add.add_argument("--db", default=".usiar/knowledge.sqlite3")
    search = ksub.add_parser("search")
    search.add_argument("query", nargs="+")
    search.add_argument("--db", default=".usiar/knowledge.sqlite3")
    search.add_argument("--verified-only", action="store_true")
    serve = sub.add_parser("serve", help="start the loopback-first HTTP API")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8765)
    serve.add_argument("--db", default=".usiar/knowledge.sqlite3")
    sandbox = sub.add_parser("sandbox-run", help="run an explicit argv command in a disposable Docker copy")
    sandbox.add_argument("path")
    sandbox.add_argument("--image", required=True, help="trusted, digest-pinned sandbox image")
    sandbox.add_argument("--timeout", type=int, default=300)
    sandbox.add_argument("--memory", default="2g")
    sandbox.add_argument("--cpus", default="2")
    sandbox.add_argument("argv", nargs=argparse.REMAINDER, help="command after --; never generated or executed automatically")
    verify = sub.add_parser("verify-patch", help="apply a proposed diff only to a disposable copy and run tests")
    verify.add_argument("path")
    verify.add_argument("--patch-file", required=True)
    verify.add_argument("--image", required=True, help="trusted, digest-pinned local Docker image")
    verify.add_argument("--timeout", type=int, default=300)
    verify.add_argument("--memory", default="2g")
    verify.add_argument("--cpus", default="2")
    verify.add_argument("argv", nargs=argparse.REMAINDER, help="test command after --")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "profile":
            _print(asdict(profile_project(args.path)))
            return 0
        if args.command == "research":
            case = load_case(args.case)
            test_argv = json.loads(args.test_argv_json) if args.test_argv_json else None
            report = ResearchEngine(KnowledgeStore(args.db)).research(
                case, args.project, args.include_source_context,
                args.verify_image, test_argv, args.verify_timeout,
            )
            _print(report.to_dict())
            return 0 if report.status != "research_incomplete" else 2
        if args.command == "sandbox-run":
            from dataclasses import asdict as to_dict
            from .sandbox import DockerSandbox
            command = args.argv
            if command and command[0] == "--":
                command = command[1:]
            if not command:
                raise ValueError("provide a command after --")
            result = DockerSandbox(args.image, args.timeout, args.memory, args.cpus).run(args.path, command)
            _print(to_dict(result))
            return 0 if result.status == "passed" else 3
        if args.command == "verify-patch":
            from .sandbox import DockerSandbox
            command = args.argv[1:] if args.argv and args.argv[0] == "--" else args.argv
            if not command:
                raise ValueError("provide a test command after --")
            patch_path = Path(args.patch_file)
            if patch_path.stat().st_size > 1_000_000:
                raise ValueError("patch file exceeds the 1 MB size limit")
            patch_text = patch_path.read_text(encoding="utf-8")
            result = DockerSandbox(args.image, args.timeout, args.memory, args.cpus).run(args.path, command, patch_text)
            _print(asdict(result))
            return 0 if result.status == "passed" else 3
        if args.command == "serve":
            from .api import serve
            serve(args.host, args.port, args.db)
            return 0
        if args.command == "knowledge" and args.knowledge_command == "add":
            record = json.loads(Path(args.pattern).read_text(encoding="utf-8"))
            _print({"pattern_id": KnowledgeStore(args.db).add(record)})
            return 0
        if args.command == "knowledge" and args.knowledge_command == "search":
            _print(KnowledgeStore(args.db).search(" ".join(args.query), include_proposed=not args.verified_only))
            return 0
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"usiar error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
