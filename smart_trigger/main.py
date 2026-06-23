"""
main.py
~~~~~~~
CLI entry point for Smart Test Trigger.

Usage examples
--------------
# Selective run — print space-separated test paths for direct pytest consumption
python -m smart_trigger.main --base-branch main

# JSON output
python -m smart_trigger.main --base-branch main --output-format json

# Write to $GITHUB_OUTPUT (GitHub Actions native)
python -m smart_trigger.main --base-branch main --output-format github-output

# Specify a custom repo path
python -m smart_trigger.main --base-branch origin/main --repo-path /workspace/myrepo

# Force full run (bypass analysis)
python -m smart_trigger.main --base-branch main --force-full-run
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from pathlib import Path

from .ast_parser import parse_imports
from .baseline import load_baseline
from .discovery import count_total_tests
from .git_utils import get_changed_files
from .graph_builder import (build_reverse_graph, find_affected_tests,
                            get_all_test_files)

# ---------------------------------------------------------------------------
# Logging setup
# ---------------------------------------------------------------------------

_LOG_FORMAT = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
_LOG_DATE_FORMAT = "%Y-%m-%dT%H:%M:%S"


def _configure_logging(verbose: bool) -> None:
    level = logging.DEBUG if verbose else logging.WARNING
    logging.basicConfig(format=_LOG_FORMAT, datefmt=_LOG_DATE_FORMAT, level=level)


# ---------------------------------------------------------------------------
# Output formatters
# ---------------------------------------------------------------------------


def _write_github_output(
    tests: list[str],
    full_run: bool,
    reason: str,
    *,
    metrics: dict | None = None,
) -> None:
    """Append key=value pairs to ``$GITHUB_OUTPUT`` file.

    GitHub Actions' native mechanism for passing step outputs to downstream
    steps. Falls back to stdout when the environment variable is unset
    (i.e. running locally).

    Output variables
    ~~~~~~~~~~~~~~~~
    - ``test_files``   — space-separated list of test file paths.
    - ``full_run``     — ``"true"`` or ``"false"``.
    - ``trigger_reason`` — human-readable explanation (empty string in
      selective mode).
    - ``total_test_count``     — total test files in the repository.
    - ``selected_test_count``  — test files selected for this run.
    - ``tests_skipped_pct``    — percentage of tests skipped.
    - ``time_saved_estimate``  — estimated seconds saved (or ``"n/a"``).
    - ``baseline_sample_count``— number of historical runs in the baseline.
    """
    if metrics is None:
        metrics = {}

    time_saved = metrics.get("time_saved_estimate")
    time_saved_str = "n/a" if time_saved is None else str(time_saved)

    output_file = os.environ.get("GITHUB_OUTPUT")
    lines = [
        f"test_files={' '.join(tests)}",
        f"full_run={str(full_run).lower()}",
        f"trigger_reason={reason}",
        f"total_test_count={metrics.get('total_test_count', 0)}",
        f"selected_test_count={metrics.get('selected_test_count', 0)}",
        f"tests_skipped_pct={metrics.get('tests_skipped_pct', 0.0)}",
        f"time_saved_estimate={time_saved_str}",
        f"baseline_sample_count={metrics.get('baseline_sample_count', 0)}",
    ]

    if output_file:
        with open(output_file, "a", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
        logging.getLogger(__name__).debug(
            "Wrote %d output variable(s) to $GITHUB_OUTPUT.", len(lines)
        )
    else:
        # Local execution: mirror output to stdout so the caller still sees it.
        for line in lines:
            print(line)


def _emit(
    tests: list[str],
    full_run: bool,
    reason: str,
    output_format: str,
    *,
    metrics: dict | None = None,
) -> None:
    """Dispatch result to the appropriate output channel.

    Parameters
    ----------
    tests:
        Sorted list of test file paths to run.
    full_run:
        Whether a full test suite run is required.
    reason:
        Explanation for full-run (empty string in selective mode).
    output_format:
        One of ``"space"`` | ``"newline"`` | ``"json"`` | ``"github-output"``.
    metrics:
        Optional dict with computed metric values for the new v1.1.0 outputs.
    """
    if output_format == "github-output":
        _write_github_output(tests, full_run, reason, metrics=metrics)
        return

    if output_format == "json":
        time_saved = (metrics or {}).get("time_saved_estimate")
        payload = {
            "full_run": full_run,
            "trigger_reason": reason,
            "test_files": tests,
            "total_test_count": (metrics or {}).get("total_test_count", 0),
            "selected_test_count": (metrics or {}).get("selected_test_count", 0),
            "tests_skipped_pct": (metrics or {}).get("tests_skipped_pct", 0.0),
            "time_saved_estimate": "n/a" if time_saved is None else time_saved,
            "baseline_sample_count": (metrics or {}).get("baseline_sample_count", 0),
        }
        print(json.dumps(payload, indent=2))
        return

    if output_format == "newline":
        print("\n".join(tests))
        return

    # Default: space-separated (pytest-compatible)
    print(" ".join(tests))


# ---------------------------------------------------------------------------
# Argument parsing
# ---------------------------------------------------------------------------


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="smart-trigger",
        description=(
            "Smart Test Trigger — emit the minimal set of tests to run "
            "based on git diff and static dependency analysis."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )

    parser.add_argument(
        "--base-branch",
        default="main",
        metavar="REF",
        help=(
            "Git ref to diff against (branch name, tag, or commit SHA). "
            "Defaults to 'main'."
        ),
    )
    parser.add_argument(
        "--head-ref",
        default="HEAD",
        metavar="REF",
        help="Current branch tip. Defaults to 'HEAD'.",
    )
    parser.add_argument(
        "--repo-path",
        default=".",
        metavar="PATH",
        help="Filesystem path to the repository root. Defaults to CWD.",
    )
    parser.add_argument(
        "--output-format",
        choices=["space", "newline", "json", "github-output"],
        default="space",
        help=(
            "Output format for the test file list.\n"
            "  space         — space-separated (default, pytest-compatible).\n"
            "  newline       — one path per line.\n"
            "  json          — structured JSON with metadata.\n"
            "  github-output — write to $GITHUB_OUTPUT (GitHub Actions)."
        ),
    )
    parser.add_argument(
        "--force-full-run",
        action="store_true",
        default=False,
        help="Skip analysis and emit all known test files (full run).",
    )
    parser.add_argument(
        "--exclude-dirs",
        nargs="*",
        metavar="DIR",
        default=None,
        help=(
            "Additional directory names to exclude from AST scanning "
            "(appended to the built-in exclusion list)."
        ),
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        default=False,
        help="Enable DEBUG-level logging to stderr.",
    )

    return parser


# ---------------------------------------------------------------------------
# Metrics computation
# ---------------------------------------------------------------------------


def _compute_metrics(
    total: int,
    selected: int,
    baseline: dict,
) -> dict:
    """Calculate the v1.1.0 metric outputs.

    Parameters
    ----------
    total:
        Total test files in the repository (from :func:`count_total_tests`).
    selected:
        Number of test files selected for this run.
    baseline:
        Baseline data from :func:`load_baseline`.

    Returns
    -------
    dict
        Keys: ``total_test_count``, ``selected_test_count``,
        ``tests_skipped_pct``, ``time_saved_estimate``,
        ``baseline_sample_count``.
    """
    skipped_pct = round((1 - selected / total) * 100, 1) if total else 0.0

    if baseline["avg_duration_seconds"] is not None and total:
        time_saved_estimate: float | None = round(
            baseline["avg_duration_seconds"] * (1 - selected / total), 1
        )
    else:
        time_saved_estimate = None

    return {
        "total_test_count": total,
        "selected_test_count": selected,
        "tests_skipped_pct": skipped_pct,
        "time_saved_estimate": time_saved_estimate,
        "baseline_sample_count": baseline["sample_count"],
    }


# ---------------------------------------------------------------------------
# Core pipeline
# ---------------------------------------------------------------------------


def run(argv: list[str] | None = None) -> int:
    """Execute the full analysis pipeline.

    Parameters
    ----------
    argv:
        Argument list (defaults to ``sys.argv[1:]``). Exposed for testing.

    Returns
    -------
    int
        Process exit code: ``0`` on success, ``1`` on unrecoverable error.
    """
    parser = _build_parser()
    args = parser.parse_args(argv)

    _configure_logging(args.verbose)
    log = logging.getLogger(__name__)

    repo_path = Path(args.repo_path).resolve()

    # -----------------------------------------------------------------------
    # Step 1: Build AST import map for the entire project.
    # -----------------------------------------------------------------------
    log.debug("Step 1 — parsing imports under '%s'.", repo_path)
    exclude_dirs: set[str] | None = (
        set(args.exclude_dirs) if args.exclude_dirs else None
    )

    try:
        import_map = parse_imports(repo_path, exclude_dirs=exclude_dirs)
    except Exception as exc:  # noqa: BLE001
        print(f"ERROR: AST parsing failed: {exc}", file=sys.stderr)
        return 1

    # -----------------------------------------------------------------------
    # Step 2: Build reverse dependency graph.
    # -----------------------------------------------------------------------
    log.debug("Step 2 — building reverse dependency graph.")
    reverse_graph = build_reverse_graph(import_map)

    # -----------------------------------------------------------------------
    # Step 3 (branch): forced full run bypasses git diff entirely.
    # -----------------------------------------------------------------------
    if args.force_full_run:
        reason = "--force-full-run flag specified."
        log.info("Full run forced: %s", reason)
        all_tests = get_all_test_files(reverse_graph)
        total = count_total_tests(str(repo_path))
        metrics = _compute_metrics(total, len(all_tests), load_baseline())
        _emit(
            all_tests, full_run=True, reason=reason,
            output_format=args.output_format, metrics=metrics,
        )
        return 0

    # -----------------------------------------------------------------------
    # Step 4: Collect changed files from git diff.
    # -----------------------------------------------------------------------
    log.debug("Step 3 — diffing '%s...%s'.", args.base_branch, args.head_ref)
    try:
        diff_result = get_changed_files(
            base_ref=args.base_branch,
            head_ref=args.head_ref,
            repo_path=repo_path,
        )
    except Exception as exc:  # noqa: BLE001
        print(f"ERROR: git diff failed: {exc}", file=sys.stderr)
        return 1

    # -----------------------------------------------------------------------
    # Step 5 (branch): infrastructure change → full run.
    # -----------------------------------------------------------------------
    if diff_result.full_run_required:
        log.info("Full run required: %s", diff_result.trigger_reason)
        all_tests = get_all_test_files(reverse_graph)
        total = count_total_tests(str(repo_path))
        metrics = _compute_metrics(total, len(all_tests), load_baseline())
        _emit(
            all_tests,
            full_run=True,
            reason=diff_result.trigger_reason,
            output_format=args.output_format,
            metrics=metrics,
        )
        return 0

    # -----------------------------------------------------------------------
    # Step 6: BFS traversal — find affected tests.
    # -----------------------------------------------------------------------
    log.debug(
        "Step 4 — BFS traversal from %d changed file(s).",
        len(diff_result.changed_py_files),
    )
    affected = find_affected_tests(diff_result.changed_py_files, reverse_graph)

    # -----------------------------------------------------------------------
    # Step 7: Compute metrics and emit result.
    # -----------------------------------------------------------------------
    total = count_total_tests(str(repo_path))
    metrics = _compute_metrics(total, len(affected), load_baseline())
    _emit(
        affected, full_run=False, reason="",
        output_format=args.output_format, metrics=metrics,
    )
    return 0


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    sys.exit(run())
