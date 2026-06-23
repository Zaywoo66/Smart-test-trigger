"""
baseline.py
~~~~~~~~~~~
Automatic baseline duration accumulation for full test suite runs.

Maintains a rolling average of historical full-run durations in a local
JSON cache file. The baseline is used to estimate time savings when
Smart Test Trigger selects a subset of tests.

Cache format (JSON)::

    {
        "avg_duration_seconds": 42.5,
        "sample_count": 7
    }

The rolling average uses a capped weight of ``MAX_SAMPLES`` to balance
accuracy (enough data points) with adaptability (recent runs matter more
as the test suite evolves).
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

#: Location of the baseline cache file, relative to the working directory.
#: This path is designed to be cached via ``actions/cache`` in CI workflows.
CACHE_PATH = Path(".smart-trigger-cache/baseline.json")

#: Default baseline when no historical data is available.
DEFAULT_BASELINE: dict = {"avg_duration_seconds": None, "sample_count": 0}

#: Maximum number of samples used as weight in the rolling average.
#: ``sample_count`` continues to grow past this value, but the weight of the
#: old average in the formula is capped at ``MAX_SAMPLES`` so that the
#: estimate stays responsive to changes in suite duration over time.
MAX_SAMPLES = 20


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def load_baseline() -> dict:
    """Load the baseline data from the cache file.

    Returns
    -------
    dict
        ``{"avg_duration_seconds": float | None, "sample_count": int}``.
        Returns :data:`DEFAULT_BASELINE` when the file does not exist or
        contains invalid JSON (never raises).
    """
    if not CACHE_PATH.exists():
        logger.debug("Baseline cache not found at '%s'.", CACHE_PATH)
        return DEFAULT_BASELINE.copy()
    try:
        data = json.loads(CACHE_PATH.read_text(encoding="utf-8"))
        logger.debug("Loaded baseline: %s", data)
        return data
    except (json.JSONDecodeError, OSError) as exc:
        logger.warning("Failed to read baseline cache: %s", exc)
        return DEFAULT_BASELINE.copy()


def update_baseline(new_duration: float) -> dict:
    """Record a new full-run duration and update the rolling average.

    Parameters
    ----------
    new_duration:
        Duration of the latest full test suite run, in seconds.

    Returns
    -------
    dict
        Updated baseline data (also persisted to :data:`CACHE_PATH`).
    """
    data = load_baseline()
    count = min(data["sample_count"], MAX_SAMPLES)
    old_avg = data["avg_duration_seconds"] or new_duration
    updated_avg = (old_avg * count + new_duration) / (count + 1)

    result = {
        "avg_duration_seconds": round(updated_avg, 1),
        "sample_count": data["sample_count"] + 1,
    }

    CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    CACHE_PATH.write_text(json.dumps(result), encoding="utf-8")
    logger.info("Baseline updated: %s", result)
    return result
