"""Standalone entry point. Run with the instructions in README.md."""

import argparse
import json
import os
import sys
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--input", help="JSON file, or - for stdin", default="sample.json"
    )
    parser.add_argument(
        "--allow",
        action="append",
        default=[],
        help="Exact operation displayed by the project",
    )
    args = parser.parse_args()
    root = Path(__file__).resolve().parent
    os.environ.setdefault("CREWAI_DISABLE_TELEMETRY", "true")
    os.environ.setdefault("OTEL_SDK_DISABLED", "true")
    from native import run

    src = (
        sys.stdin.read()
        if args.input == "-"
        else (root / args.input).read_text(encoding="utf-8")
    )
    result = run(json.loads(src), args.allow)
    print("LOOMFIELD_RESULT " + json.dumps(result, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        # Preserve the cause even when a framework appends diagnostic traceback notes.
        raise SystemExit(f"{type(exc).__name__}: {exc}") from None
