# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.1.0] - 2026-06-23

### Added
- `total_test_count` output — total test files discovered in the repository
- `selected_test_count` output — test files selected for the current PR
- `tests_skipped_pct` output — percentage of tests skipped
- `time_saved_estimate` output — estimated seconds saved based on baseline
- `baseline_sample_count` output — number of historical runs used for baseline
- `baseline.py` module for automatic baseline duration accumulation
- `cli_update_baseline` CLI for recording full-run durations
- Sticky PR comment step example showing test trigger metrics

## [0.1.0] - Initial Release

- Initial core functionality
- AST-based test dependency analysis
- GitHub Action integration
