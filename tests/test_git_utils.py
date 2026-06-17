import subprocess
from unittest.mock import patch

import pytest

from smart_trigger.git_utils import get_changed_files


@patch("smart_trigger.git_utils.subprocess.run")
def test_get_changed_files_success(mock_run):
    """Scenario 1: Successful return of changed Python files."""
    # Setup mock
    mock_run.return_value.stdout = "src/main.py\nsrc/utils.py\nREADME.md\n"

    result = get_changed_files()

    assert result.full_run_required is False
    assert result.trigger_reason == ""
    assert result.changed_py_files == ["src/main.py", "src/utils.py"]
    
    # Assert git commands
    mock_run.assert_called_once()
    args = mock_run.call_args[0][0]
    assert "diff" in args
    assert "--name-only" in args


@patch("smart_trigger.git_utils.subprocess.run")
def test_get_changed_files_git_failure(mock_run):
    """Scenario 2: Both 3-dot and 2-dot diff fail, should fallback to full-run."""
    # Setup mock to raise error
    mock_run.side_effect = subprocess.CalledProcessError(128, ["git", "diff"])

    result = get_changed_files()

    assert result.full_run_required is True
    assert "git diff command failed" in result.trigger_reason
    assert result.changed_py_files == []
    
    # Assert git commands tried both 3-dot and 2-dot
    assert mock_run.call_count == 2


@patch("smart_trigger.git_utils.subprocess.run")
def test_get_changed_files_infra_change(mock_run):
    """Scenario 3: Infrastructure file changed, should trigger full-run."""
    # Setup mock to return an infra file
    mock_run.return_value.stdout = "src/main.py\npyproject.toml\n"

    result = get_changed_files()

    assert result.full_run_required is True
    assert "Infrastructure file changed" in result.trigger_reason
    assert "pyproject.toml" in result.trigger_reason
    assert result.changed_py_files == []
