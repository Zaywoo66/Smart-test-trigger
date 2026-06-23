"""
smart_trigger
~~~~~~~~~~~~~
Smart Test Trigger — a dependency-aware test selector for CI/CD pipelines.

Analyses git diff output, parses Python import graphs via AST, and emits
the minimal set of test files that must be re-run after a given change set.
"""

__version__ = "1.1.0"
__all__ = ["git_utils", "ast_parser", "graph_builder", "main", "baseline", "discovery", "cli_update_baseline"]
