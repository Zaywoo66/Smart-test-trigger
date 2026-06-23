"""
Tests for smart_trigger.discovery — test file counting logic.

Uses pytest's ``tmp_path`` fixture to create real (but temporary) directory
trees so the tests exercise the actual glob-based file walk without mocks.
"""

from smart_trigger.discovery import count_total_tests


class TestCountTotalTests:
    """Unit tests for count_total_tests()."""

    def test_counts_test_prefix_files(self, tmp_path):
        """Files matching ``test_*.py`` pattern are counted."""
        (tmp_path / "test_foo.py").write_text("# test")
        (tmp_path / "test_bar.py").write_text("# test")
        (tmp_path / "helper.py").write_text("# not a test")

        assert count_total_tests(str(tmp_path)) == 2

    def test_counts_test_suffix_files(self, tmp_path):
        """Files matching ``*_test.py`` pattern are counted."""
        (tmp_path / "foo_test.py").write_text("# test")
        (tmp_path / "bar_test.py").write_text("# test")
        (tmp_path / "utils.py").write_text("# not a test")

        assert count_total_tests(str(tmp_path)) == 2

    def test_counts_both_patterns(self, tmp_path):
        """Both ``test_*.py`` and ``*_test.py`` files are counted."""
        (tmp_path / "test_alpha.py").write_text("# test")
        (tmp_path / "beta_test.py").write_text("# test")
        (tmp_path / "gamma.py").write_text("# not a test")

        assert count_total_tests(str(tmp_path)) == 2

    def test_no_double_counting(self, tmp_path):
        """A file named ``test_something_test.py`` is counted only once."""
        (tmp_path / "test_something_test.py").write_text("# matches both patterns")

        assert count_total_tests(str(tmp_path)) == 1

    def test_recursive_discovery(self, tmp_path):
        """Test files in nested subdirectories are discovered."""
        sub = tmp_path / "tests" / "unit"
        sub.mkdir(parents=True)
        (sub / "test_deep.py").write_text("# deep test")
        (tmp_path / "test_top.py").write_text("# top-level test")

        assert count_total_tests(str(tmp_path)) == 2

    def test_empty_directory_returns_zero(self, tmp_path):
        """An empty directory returns 0 (no crash)."""
        assert count_total_tests(str(tmp_path)) == 0

    def test_no_test_files_returns_zero(self, tmp_path):
        """A directory with only non-test Python files returns 0."""
        (tmp_path / "main.py").write_text("# app code")
        (tmp_path / "utils.py").write_text("# utility")
        (tmp_path / "config.json").write_text("{}")

        assert count_total_tests(str(tmp_path)) == 0

    def test_non_python_files_ignored(self, tmp_path):
        """Files with test-like names but non-.py extensions are ignored."""
        (tmp_path / "test_data.txt").write_text("not python")
        (tmp_path / "test_config.yaml").write_text("not python")
        (tmp_path / "test_real.py").write_text("# real test")

        assert count_total_tests(str(tmp_path)) == 1
