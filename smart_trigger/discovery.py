"""
discovery.py
~~~~~~~~~~~~
Test file discovery — filesystem-based count of all test files in a repo.

This module is independent of the AST-based dependency graph. It provides a
simple glob-based count of test files for reporting metrics.
"""

from __future__ import annotations

import glob


def count_total_tests(repo_path: str) -> int:
    """Count the total number of test files in the repository.

    Scans *repo_path* recursively for files matching ``test_*.py`` or
    ``*_test.py`` — the two standard pytest discovery patterns.

    Parameters
    ----------
    repo_path:
        Absolute or relative path to the repository root.

    Returns
    -------
    int
        Number of unique test files found.  Returns ``0`` when the
        directory contains no test files (never raises).
    """
    patterns = [f"{repo_path}/**/test_*.py", f"{repo_path}/**/*_test.py"]
    files: set[str] = set()
    for pattern in patterns:
        files.update(glob.glob(pattern, recursive=True))
    return len(files)
