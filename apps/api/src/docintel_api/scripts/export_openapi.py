"""Export OpenAPI spec to docs/api/openapi.json.

Per MTS §7.3 — generate the SDK contract from the live FastAPI app.
Run: `python -m docintel_api.scripts.export_openapi [--output PATH]`.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path


def export_openapi(*, output: Path) -> None:
    """Build the FastAPI app, dump its openapi() schema to JSON."""
    from docintel_api.main import create_app

    app = create_app()
    schema = app.openapi()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(schema, indent=2, sort_keys=True), encoding="utf-8")
    print(f"✓ Wrote OpenAPI spec to {output}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Export DocIntel OpenAPI spec.")
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("docs/api/openapi.json"),
        help="Output path (default: docs/api/openapi.json)",
    )
    args = parser.parse_args(argv)
    export_openapi(output=args.output)
    return 0


if __name__ == "__main__":
    sys.exit(main())