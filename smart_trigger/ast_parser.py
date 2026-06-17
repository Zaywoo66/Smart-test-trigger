"""
ast_parser.py
~~~~~~~~~~~~~
Static import extractor — zero code execution, AST only.

Responsibilities
----------------
- Walk all Python files under a given root directory.
- Parse each file with ``ast.parse()`` (read-only, no ``exec``/``eval``).
- Collect ``Import`` and ``ImportFrom`` nodes.
- Resolve module names to relative filesystem paths where possible.
- Return a mapping of ``{source_file: set[imported_file]}``.

Design note: resolution is *best-effort*. Packages installed in
site-packages are tracked by name only and will simply produce no edge
in the dependency graph (they are not project-local files and therefore
cannot be test targets).
"""

from __future__ import annotations

import ast
import logging
from pathlib import Path

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Types
# ---------------------------------------------------------------------------

#: Maps a normalised file path to the set of project-local files it imports.
ImportMap = dict[str, set[str]]


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _module_to_path(
    module_name: str,
    from_file: Path,
    repo_root: Path,
) -> str | None:
    """Attempt to resolve *module_name* to a ``.py`` file path.

    Resolution order
    ----------------
    1. Relative to the importing file's directory (handles intra-package
       imports where ``sys.path`` includes the package root).
    2. Relative to *repo_root* (handles ``src/`` layouts and top-level
       packages).

    Parameters
    ----------
    module_name:
        Dotted module name as it appears in the source (e.g. ``"utils.helpers"``).
    from_file:
        Absolute path of the file that contains the import statement.
    repo_root:
        Absolute path to the repository root used as the resolution anchor.

    Returns
    -------
    str | None
        Repo-root-relative path (forward slashes) if the file was found,
        ``None`` otherwise.
    """
    parts = module_name.split(".")
    candidate_rel = Path(*parts)

    # Try as a module file first, then as a package __init__
    for suffix in (".py", "/__init__.py"):
        candidate_str = str(candidate_rel) + suffix

        # Strategy 1: relative to the importing file's package
        sibling = from_file.parent / candidate_str
        if sibling.exists():
            return sibling.resolve().relative_to(repo_root).as_posix()

        # Strategy 2: relative to repo root
        rooted = repo_root / candidate_str
        if rooted.exists():
            return rooted.resolve().relative_to(repo_root).as_posix()

    return None


def _resolve_relative_import(
    level: int,
    module: str | None,
    from_file: Path,
    repo_root: Path,
) -> str | None:
    """Resolve a relative import (``from . import x``, ``from .. import y``).

    Parameters
    ----------
    level:
        Number of leading dots in the ``from`` clause (1 = current package,
        2 = parent package, …).
    module:
        Optional dotted suffix after the dots (may be ``None`` for
        ``from . import name``).
    from_file:
        Absolute path of the importing file.
    repo_root:
        Repository root.
    """
    # Walk up *level* directories from the importing file's directory.
    anchor = from_file.parent
    for _ in range(level - 1):
        anchor = anchor.parent

    if module:
        parts = module.split(".")
        candidate = anchor.joinpath(*parts)
    else:
        candidate = anchor

    for path in (candidate.with_suffix(".py"), candidate / "__init__.py"):
        if path.exists():
            try:
                return path.resolve().relative_to(repo_root).as_posix()
            except ValueError:
                # Path escaped repo root — ignore
                pass

    return None


class _ImportVisitor(ast.NodeVisitor):
    """Collect all imported modules from a single AST tree."""

    def __init__(self, source_file: Path, repo_root: Path) -> None:
        self._source_file = source_file
        self._repo_root = repo_root
        self.imports: set[str] = set()

    # ------------------------------------------------------------------
    # Visitor methods
    # ------------------------------------------------------------------

    def visit_Import(self, node: ast.Import) -> None:  # noqa: N802
        """Handle ``import foo``, ``import foo.bar``."""
        for alias in node.names:
            resolved = _module_to_path(alias.name, self._source_file, self._repo_root)
            if resolved:
                self.imports.add(resolved)
        self.generic_visit(node)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:  # noqa: N802
        """Handle ``from foo import bar`` and ``from . import baz``."""
        if node.level and node.level > 0:
            # Relative import
            resolved = _resolve_relative_import(
                node.level, node.module, self._source_file, self._repo_root
            )
            if resolved:
                self.imports.add(resolved)
        elif node.module:
            # Absolute import
            resolved = _module_to_path(node.module, self._source_file, self._repo_root)
            if resolved:
                self.imports.add(resolved)
        self.generic_visit(node)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def parse_imports(
    repo_root: str | Path,
    *,
    exclude_dirs: set[str] | None = None,
) -> ImportMap:
    """Build a full import map for all Python files under *repo_root*.

    Parameters
    ----------
    repo_root:
        Root directory of the repository to scan.
    exclude_dirs:
        Directory names to skip (default: ``{".git", "__pycache__", ".venv",
        "venv", ".tox", "node_modules"}``).

    Returns
    -------
    ImportMap
        ``{repo_relative_path: set[repo_relative_path]}`` — each key maps
        to the set of *other project-local* files it imports.
        Paths use forward slashes regardless of host OS.

    Notes
    -----
    - Files that cannot be parsed (syntax errors, encoding issues) are
      silently skipped with a ``WARNING`` log entry so that a single bad
      file does not abort the entire analysis.
    - The function never executes any project code (no ``exec``/``eval``/
      ``importlib``). It is safe to run on untrusted repositories.
    """
    repo_root = Path(repo_root).resolve()
    skip_dirs: set[str] = exclude_dirs or {
        ".git",
        "__pycache__",
        ".venv",
        "venv",
        ".tox",
        "node_modules",
        ".mypy_cache",
        ".pytest_cache",
    }

    import_map: ImportMap = {}

    py_files = [
        p
        for p in repo_root.rglob("*.py")
        if not any(part in skip_dirs for part in p.parts)
    ]

    logger.debug("Scanning %d Python files under '%s'.", len(py_files), repo_root)

    for py_file in py_files:
        rel_path = py_file.relative_to(repo_root).as_posix()

        try:
            source = py_file.read_text(encoding="utf-8", errors="replace")
            tree = ast.parse(source, filename=str(py_file))
        except SyntaxError as exc:
            logger.warning("Skipping '%s' — syntax error: %s", rel_path, exc)
            continue
        except OSError as exc:
            logger.warning("Skipping '%s' — I/O error: %s", rel_path, exc)
            continue

        visitor = _ImportVisitor(py_file, repo_root)
        visitor.visit(tree)

        import_map[rel_path] = visitor.imports
        logger.debug("'%s' imports: %s", rel_path, visitor.imports)

    logger.info("Import map built: %d files indexed.", len(import_map))
    return import_map
