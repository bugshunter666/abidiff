"""Command line entry point for abidiff."""

from __future__ import annotations

import argparse
import json
import sys
from typing import List, Optional

from .core import AbiError, Diff, diff_abis, load_abi_file

EXIT_OK = 0
EXIT_DIFFERENCES = 1
EXIT_USAGE = 2


def _format_text(diff: Diff, old_path: str, new_path: str) -> str:
    lines: List[str] = [f"old: {old_path}", f"new: {new_path}", ""]
    if not diff.changes:
        lines.append("no changes")
        return "\n".join(lines)

    lines.append(f"breaking changes: {len(diff.breaking)}")
    for change in diff.breaking:
        lines.append(f"  {change.kind}: {change.signature}  ({change.detail})")
    if not diff.breaking:
        lines.append("  none")

    lines.append("")
    lines.append(f"non-breaking changes: {len(diff.non_breaking)}")
    for change in diff.non_breaking:
        lines.append(f"  {change.kind}: {change.signature}  ({change.detail})")
    if not diff.non_breaking:
        lines.append("  none")
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="abidiff",
        description="Compare two contract ABIs and report breaking and non-breaking changes.",
    )
    parser.add_argument("old", help="path to the old ABI JSON file")
    parser.add_argument("new", help="path to the new ABI JSON file")
    parser.add_argument("--json", action="store_true", help="print the result as JSON")
    parser.add_argument(
        "--fail-on-breaking",
        action="store_true",
        help="exit 1 only when a breaking change is found, and 0 when the differences are all non-breaking",
    )
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        old_abi = load_abi_file(args.old)
        new_abi = load_abi_file(args.new)
    except (OSError, AbiError) as exc:
        print(f"abidiff: {exc}", file=sys.stderr)
        return EXIT_USAGE

    diff = diff_abis(old_abi, new_abi)

    if args.json:
        print(json.dumps(diff.as_dict(), indent=2, sort_keys=False))
    else:
        print(_format_text(diff, args.old, args.new))

    if not diff.changes:
        return EXIT_OK
    if args.fail_on_breaking:
        return EXIT_DIFFERENCES if diff.is_breaking else EXIT_OK
    return EXIT_DIFFERENCES


if __name__ == "__main__":
    raise SystemExit(main())
