"""
cli_update_baseline.py
~~~~~~~~~~~~~~~~~~~~~~
Minimal CLI entry point for recording a full test-run duration.

Designed to be called from a CI workflow step *after* a full pytest run::

    python -m smart_trigger.cli_update_baseline --duration 42.5

This runs *outside* the Docker container action, in the runner's own
Python environment, so it can write to the cached
``.smart-trigger-cache/`` directory.
"""

from __future__ import annotations

import argparse
import json

from .baseline import update_baseline


def main() -> None:
    """Parse ``--duration`` and update the baseline cache."""
    parser = argparse.ArgumentParser(
        prog="smart_trigger.cli_update_baseline",
        description="Record a full test-suite run duration into the baseline cache.",
    )
    parser.add_argument(
        "--duration",
        type=float,
        required=True,
        help="Duration of the full test run in seconds.",
    )
    args = parser.parse_args()
    result = update_baseline(args.duration)
    print(json.dumps(result))


if __name__ == "__main__":
    main()
