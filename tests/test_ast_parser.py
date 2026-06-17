import ast
from pathlib import Path
from unittest.mock import patch

import pytest

from smart_trigger.ast_parser import _ImportVisitor, parse_imports


def test_import_visitor_direct_ast():
    """Test import extraction by passing code string directly to ast.parse."""
    code = """
import sys
from os import path
from . import local_module
from ..parent import helper
import pkg.subpkg.module
"""
    tree = ast.parse(code)

    source_file = Path("/repo/src/module/current.py")
    repo_root = Path("/repo")

    visitor = _ImportVisitor(source_file, repo_root)

    def mock_exists_side_effect(self):
        """
        Return True only for our simulated repository paths,
        rejecting standard libraries like 'sys' or 'os'.
        """
        path_str = str(self)
        # We simulate that only these specific directories exist in our repo
        if any(d in path_str for d in ("src", "pkg", "parent")):
            return True
        return False

    with patch("pathlib.Path.exists", side_effect=mock_exists_side_effect, autospec=True):
        visitor.visit(tree)

    imports = visitor.imports

    # Ensure valid local modules were resolved correctly
    assert "src/module/local_module.py" in imports
    assert "src/parent/helper.py" in imports
    assert "pkg/subpkg/module.py" in imports

    # Ensure standard libraries were NOT resolved as local files
    assert not any("sys" in imp for imp in imports)
    assert not any("os" in imp for imp in imports)


@patch("pathlib.Path.rglob")
def test_parse_imports_with_mock(mock_rglob):
    """Test full parse_imports using mocked rglob and read_text."""
    # Setup a mock file tree
    repo_root = Path("/fake_repo")

    file_a = repo_root / "src" / "a.py"
    file_b = repo_root / "src" / "b.py"

    mock_rglob.return_value = [file_a, file_b]

    # We will mock read_text to return different code for each file
    def mock_read_text(*args, **kwargs):
        if str(args[0]).endswith("a.py"):
            return "from . import b"
        elif str(args[0]).endswith("b.py"):
            return "import json\nimport sys"
        return ""

    with patch("pathlib.Path.read_text", side_effect=mock_read_text):
        with patch("pathlib.Path.exists", side_effect=lambda self: self.name == "b.py", autospec=True):
            import_map = parse_imports(repo_root)

    assert "src/a.py" in import_map
    assert "src/b.py" in import_map

    # a.py imports b.py
    assert "src/b.py" in import_map["src/a.py"]
    # b.py imports stdlib (json, sys), but they won't exist locally since exists() is false for them
    assert len(import_map["src/b.py"]) == 0
