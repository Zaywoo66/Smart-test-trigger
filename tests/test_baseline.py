"""
Tests for smart_trigger.baseline — baseline duration accumulation logic.

Uses pytest's ``tmp_path`` fixture to isolate cache file I/O per test.
"""

import json

from smart_trigger.baseline import (
    DEFAULT_BASELINE,
    MAX_SAMPLES,
    load_baseline,
    update_baseline,
)


class TestLoadBaseline:
    """Unit tests for load_baseline()."""

    def test_returns_default_when_no_file(self, tmp_path, monkeypatch):
        """When the cache file does not exist, return the default dict."""
        monkeypatch.setattr(
            "smart_trigger.baseline.CACHE_PATH",
            tmp_path / "nonexistent" / "baseline.json",
        )
        result = load_baseline()
        assert result == DEFAULT_BASELINE
        assert result["avg_duration_seconds"] is None
        assert result["sample_count"] == 0

    def test_returns_default_on_corrupt_json(self, tmp_path, monkeypatch):
        """When the cache file contains invalid JSON, return the default."""
        cache_file = tmp_path / "baseline.json"
        cache_file.write_text("NOT VALID JSON {{{")
        monkeypatch.setattr("smart_trigger.baseline.CACHE_PATH", cache_file)

        result = load_baseline()
        assert result == DEFAULT_BASELINE

    def test_loads_valid_cache(self, tmp_path, monkeypatch):
        """When a valid cache file exists, load it correctly."""
        cache_file = tmp_path / "baseline.json"
        data = {"avg_duration_seconds": 42.5, "sample_count": 3}
        cache_file.write_text(json.dumps(data))
        monkeypatch.setattr("smart_trigger.baseline.CACHE_PATH", cache_file)

        result = load_baseline()
        assert result["avg_duration_seconds"] == 42.5
        assert result["sample_count"] == 3

    def test_returns_independent_copies(self, tmp_path, monkeypatch):
        """Each call returns a fresh dict — mutations don't leak."""
        monkeypatch.setattr(
            "smart_trigger.baseline.CACHE_PATH",
            tmp_path / "nonexistent.json",
        )
        a = load_baseline()
        b = load_baseline()
        a["sample_count"] = 999
        assert b["sample_count"] == 0


class TestUpdateBaseline:
    """Unit tests for update_baseline()."""

    def test_first_update_creates_file(self, tmp_path, monkeypatch):
        """First call with no prior data creates the cache file."""
        cache_file = tmp_path / "cache" / "baseline.json"
        monkeypatch.setattr("smart_trigger.baseline.CACHE_PATH", cache_file)

        result = update_baseline(60.0)

        assert cache_file.exists()
        assert result["avg_duration_seconds"] == 60.0
        assert result["sample_count"] == 1

    def test_accumulates_average(self, tmp_path, monkeypatch):
        """Successive calls compute a running average correctly."""
        cache_file = tmp_path / "baseline.json"
        monkeypatch.setattr("smart_trigger.baseline.CACHE_PATH", cache_file)

        # First call: avg = 60.0
        update_baseline(60.0)
        # Second call: avg = (60 * 1 + 120) / 2 = 90.0
        result = update_baseline(120.0)

        assert result["avg_duration_seconds"] == 90.0
        assert result["sample_count"] == 2

    def test_sample_count_grows_unbounded(self, tmp_path, monkeypatch):
        """sample_count keeps growing past MAX_SAMPLES."""
        cache_file = tmp_path / "baseline.json"
        monkeypatch.setattr("smart_trigger.baseline.CACHE_PATH", cache_file)

        for i in range(MAX_SAMPLES + 5):
            result = update_baseline(100.0)

        assert result["sample_count"] == MAX_SAMPLES + 5

    def test_weight_capped_at_max_samples(self, tmp_path, monkeypatch):
        """Old average weight is capped at MAX_SAMPLES in the rolling avg.

        After MAX_SAMPLES identical durations, introducing a very different
        value should shift the average more than if weight were unbounded.
        """
        cache_file = tmp_path / "baseline.json"
        monkeypatch.setattr("smart_trigger.baseline.CACHE_PATH", cache_file)

        # Fill with MAX_SAMPLES durations of 100.0
        for _ in range(MAX_SAMPLES):
            update_baseline(100.0)

        # Now add one outlier of 200.0
        # With capped weight: avg = (100 * 20 + 200) / 21 ≈ 104.8
        result = update_baseline(200.0)
        expected = round((100.0 * MAX_SAMPLES + 200.0) / (MAX_SAMPLES + 1), 1)
        assert result["avg_duration_seconds"] == expected
        assert result["sample_count"] == MAX_SAMPLES + 1

    def test_persists_to_disk(self, tmp_path, monkeypatch):
        """Data is written to disk and survives a fresh load_baseline()."""
        cache_file = tmp_path / "baseline.json"
        monkeypatch.setattr("smart_trigger.baseline.CACHE_PATH", cache_file)

        update_baseline(50.0)
        loaded = load_baseline()

        assert loaded["avg_duration_seconds"] == 50.0
        assert loaded["sample_count"] == 1

    def test_recovers_from_corrupt_file(self, tmp_path, monkeypatch):
        """If the existing file is corrupt, update treats it as first run."""
        cache_file = tmp_path / "baseline.json"
        cache_file.write_text("CORRUPT!!!")
        monkeypatch.setattr("smart_trigger.baseline.CACHE_PATH", cache_file)

        result = update_baseline(75.0)

        assert result["avg_duration_seconds"] == 75.0
        assert result["sample_count"] == 1
