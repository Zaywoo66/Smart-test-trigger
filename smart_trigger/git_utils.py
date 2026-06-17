"""
git_utils.py
~~~~~~~~~~~~
Thin wrapper around git CLI for extracting changed files from a diff.

Responsibilities
----------------
- Run ``git diff --name-only <base>..<head>`` via subprocess.
- Identify changed Python source files.
- Detect infrastructure-level changes that mandate a full test run.

No third-party dependencies — stdlib only.
"""

from __future__ import annotations

import logging
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

#: Files whose modification signals that the entire environment may have
#: changed, making selective testing unreliable.
INFRA_TRIGGER_FILES: frozenset[str] = frozenset(
    {
        "requirements.txt",
        "requirements-dev.txt",
        "requirements-test.txt",
        "Dockerfile",
        "docker-compose.yml",
        "docker-compose.yaml",
        "pyproject.toml",
        "setup.py",
        "setup.cfg",
        ".github/workflows",  # prefix match handled separately
    }
)


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class DiffResult:
    """Structured result of a git diff operation.

    Attributes
    ----------
    changed_py_files:
        Relative paths (as strings) of modified Python source files.
    full_run_required:
        ``True`` when an infrastructure file was changed and the caller
        should trigger a full test suite rather than a selective run.
    trigger_reason:
        Human-readable explanation for why ``full_run_required`` is set,
        or an empty string when selective mode is active.
    """

    changed_py_files: list[str] = field(default_factory=list)
    full_run_required: bool = False
    trigger_reason: str = ""


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _run_git(args: list[str], cwd: str | Path) -> str:
    """Execute a git sub-command and return stdout as a string.

    Parameters
    ----------
    args:
        Arguments passed after ``git``, e.g. ``["diff", "--name-only"]``.
    cwd:
        Working directory for the git process.

    Raises
    ------
    subprocess.CalledProcessError
        When git exits with a non-zero status code.
    FileNotFoundError
        When the ``git`` binary is not found on ``PATH``.
    """
    cmd = ["git", *args]
    logger.debug("Running: %s (cwd=%s)", " ".join(cmd), cwd)
    result = subprocess.run(
        cmd,
        cwd=str(cwd),
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout


def _is_infra_file(path: str) -> bool:
    """Return ``True`` if *path* matches any known infrastructure trigger."""
    name = Path(path).name
    if name in INFRA_TRIGGER_FILES:
        return True
    # Prefix match for workflow directories
    if ".github/workflows" in path.replace("\\", "/"):
        return True
    return False


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def get_changed_files(
    base_ref: str = "main",
    head_ref: str = "HEAD",
    repo_path: str | Path = ".",
) -> DiffResult:
    """Return the set of Python files changed between *base_ref* and *head_ref*.

    Parameters
    ----------
    base_ref:
        The branch or commit to diff against (e.g. ``"main"``).
    head_ref:
        The current branch tip (default ``"HEAD"``).
    repo_path:
        Filesystem path to the root of the git repository.

    Returns
    -------
    DiffResult
        See :class:`DiffResult` for field semantics.

    Notes
    -----
    Uses ``git diff --name-only`` with the three-dot range syntax
    (``base...head``) so that only commits unique to the feature branch
    are considered, not unrelated commits on *base_ref* since the branch
    point.
    """
    repo_path = Path(repo_path).resolve()

    try:
        raw = _run_git(
            ["diff", "--name-only", f"{base_ref}...{head_ref}"],
            cwd=repo_path,
        )
    except subprocess.CalledProcessError as exc:
        # Fallback: if the three-dot syntax fails (shallow clone, detached
        # HEAD, etc.) attempt a two-dot diff before propagating the error.
        logger.warning(
            "Three-dot diff failed (%s). Retrying with two-dot syntax.", exc.returncode
        )
        try:
            raw = _run_git(
                ["diff", "--name-only", f"{base_ref}..{head_ref}"],
                cwd=repo_path,
            )
        except subprocess.CalledProcessError:
            logger.error(
                "git diff failed. Signalling full run as a safe fallback."
            )
            return DiffResult(
                full_run_required=True,
                trigger_reason="git diff command failed — cannot determine changed files",
            )

    all_changed: list[str] = [
        line.strip() for line in raw.splitlines() if line.strip()
    ]

    logger.debug("All changed files (%d): %s", len(all_changed), all_changed)

    # -----------------------------------------------------------------------
    # Infrastructure check — conservative: one infra file → full run
    # -----------------------------------------------------------------------
    for path in all_changed:
        if _is_infra_file(path):
            reason = (
                f"Infrastructure file changed: '{path}'. "
                "Cannot guarantee environment stability — full test run required."
            )
            logger.info(reason)
            return DiffResult(full_run_required=True, trigger_reason=reason)

    # -----------------------------------------------------------------------
    # Filter to Python source files only
    # -----------------------------------------------------------------------
    py_files = [p for p in all_changed if p.endswith(".py")]
    logger.info(
        "Selective mode: %d Python file(s) changed out of %d total.",
        len(py_files),
        len(all_changed),
    )
    return DiffResult(changed_py_files=py_files)
