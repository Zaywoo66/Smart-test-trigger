"""
graph_builder.py
~~~~~~~~~~~~~~~~
Dependency graph construction and BFS-based impact analysis.

Responsibilities
----------------
- Accept an ``ImportMap`` (produced by ``ast_parser``) and invert it into a
  *reverse dependency graph*: ``dependents[X]`` = set of files that import X.
- Given a set of changed files, perform a Breadth-First Search on the reverse
  graph to collect every file transitively affected by the change.
- Filter the result to test files only.

Graph representation
--------------------
We use ``dict[str, set[str]]`` (adjacency list) throughout. No third-party
graph library is required — the graph is small enough that the stdlib
``collections.deque`` BFS implementation is both correct and fast.

Edge direction semantics
------------------------
The raw ``ImportMap`` stores FORWARD edges: ``A → B`` means "A imports B".
For impact analysis we need REVERSE edges: ``B → A`` means "if B changes,
A is affected". The inversion is performed once at build time in O(E) time.
"""

from __future__ import annotations

import logging
from collections import deque
from pathlib import Path

from .ast_parser import ImportMap

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Types
# ---------------------------------------------------------------------------

#: Adjacency list: node → set of nodes that depend on it (reverse edges).
ReverseDependencyGraph = dict[str, set[str]]


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

#: A file is classified as a test if its name starts with "test_" OR if any
#: component of its path equals "tests" or "test".
_TEST_NAME_PREFIXES = ("test_",)
_TEST_DIR_NAMES = {"tests", "test"}


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _is_test_file(path: str) -> bool:
    """Return ``True`` if *path* is a test file by naming convention.

    Conventions recognised
    ~~~~~~~~~~~~~~~~~~~~~~
    - Filename starts with ``test_`` (pytest default discovery).
    - File lives inside a directory named ``tests`` or ``test`` at any depth.

    Parameters
    ----------
    path:
        Repository-relative path with forward slashes (e.g. ``"tests/test_utils.py"``).
    """
    p = Path(path)
    if any(p.name.startswith(prefix) for prefix in _TEST_NAME_PREFIXES):
        return True
    if any(part in _TEST_DIR_NAMES for part in p.parts):
        return True
    return False


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def build_reverse_graph(import_map: ImportMap) -> ReverseDependencyGraph:
    """Invert the forward import map into a reverse dependency graph.

    For each edge ``importer → imported`` in *import_map*, add the reverse
    edge ``imported → importer`` to the result.

    Parameters
    ----------
    import_map:
        Output of :func:`ast_parser.parse_imports`.

    Returns
    -------
    ReverseDependencyGraph
        ``{file: set[files_that_import_file]}``
    """
    graph: ReverseDependencyGraph = {}

    # Ensure every known file appears as a key, even if nothing imports it.
    for source in import_map:
        graph.setdefault(source, set())

    for importer, imported_set in import_map.items():
        for imported in imported_set:
            graph.setdefault(imported, set())
            if importer != imported:  # guard against self-imports
                graph[imported].add(importer)

    logger.debug(
        "Reverse graph built: %d nodes, %d edges.",
        len(graph),
        sum(len(v) for v in graph.values()),
    )
    return graph


def find_affected_tests(
    changed_files: list[str],
    graph: ReverseDependencyGraph,
    *,
    include_changed_tests: bool = True,
) -> list[str]:
    """BFS from *changed_files* over the reverse dependency graph.

    Starting from each changed file, traverse the reverse edges to discover
    every file that (directly or transitively) depends on the change.
    Filter the resulting set to test files.

    Parameters
    ----------
    changed_files:
        Repo-relative paths of the files that were modified (output of
        :func:`git_utils.get_changed_files`).
    graph:
        Reverse dependency graph from :func:`build_reverse_graph`.
    include_changed_tests:
        When ``True`` (default) and a changed file is itself a test, include
        it even if nothing else imports it. This handles the common case of
        editing a test file directly.

    Returns
    -------
    list[str]
        Sorted, deduplicated list of test file paths that must be executed.
    """
    if not changed_files:
        logger.info("No changed Python files — no tests to run.")
        return []

    visited: set[str] = set()
    queue: deque[str] = deque()

    # Seed the BFS with changed files that appear in the graph.
    for f in changed_files:
        if f not in visited:
            visited.add(f)
            queue.append(f)
            if f not in graph:
                logger.debug(
                    "'%s' not found in dependency graph (new file or outside scan root).",
                    f,
                )

    # BFS traversal over reverse edges.
    while queue:
        current = queue.popleft()
        for dependent in graph.get(current, ()):
            if dependent not in visited:
                visited.add(dependent)
                queue.append(dependent)

    logger.debug("BFS visited %d node(s) total.", len(visited))

    # Collect test files from the visited set.
    affected_tests: set[str] = {node for node in visited if _is_test_file(node)}

    # Optionally include test files that were directly changed but have no
    # reverse dependents (i.e. they weren't reached via the graph).
    if include_changed_tests:
        for f in changed_files:
            if _is_test_file(f):
                affected_tests.add(f)

    result = sorted(affected_tests)
    logger.info(
        "Found %d affected test file(s): %s", len(result), result
    )
    return result


def get_all_test_files(graph: ReverseDependencyGraph) -> list[str]:
    """Return all test files known to the dependency graph.

    Used when a full-run is required — emits every test file discovered
    during the AST scan rather than an unbounded ``find`` command.

    Parameters
    ----------
    graph:
        Reverse dependency graph from :func:`build_reverse_graph`.

    Returns
    -------
    list[str]
        Sorted list of all test file paths in the graph.
    """
    return sorted(node for node in graph if _is_test_file(node))
