#!/usr/bin/env python3
"""Pin a Helm chart to the exact OCI image digest emitted by CI."""
from __future__ import annotations

import argparse
import re
from pathlib import Path

DIGEST_RE = re.compile(r"^sha256:[a-f0-9]{64}$")
DIGEST_LINE = re.compile(r'(?m)^([ \t]*digest:[ \t]*)""([ \t]*(?:#.*)?)$')


def pin_image_digest(chart_dir: str | Path, digest: str) -> Path:
    if not isinstance(digest, str) or not DIGEST_RE.fullmatch(digest):
        raise ValueError("image digest must be sha256 followed by exactly 64 lowercase hexadecimal characters")

    chart = Path(chart_dir).resolve(strict=True)
    if not chart.is_dir():
        raise ValueError("chart_dir must be a directory")
    values_path = chart / "values.yaml"
    original = values_path.read_text(encoding="utf-8")
    updated, replacements = DIGEST_LINE.subn(
        lambda match: f'{match.group(1)}"{digest}"{match.group(2)}',
        original,
    )
    if replacements != 1:
        raise ValueError(
            f"expected exactly one empty image.digest placeholder in {values_path}, found {replacements}"
        )

    values_path.write_text(updated, encoding="utf-8")
    return values_path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("chart_dir", type=Path)
    parser.add_argument("digest")
    args = parser.parse_args()
    pin_image_digest(args.chart_dir, args.digest)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
