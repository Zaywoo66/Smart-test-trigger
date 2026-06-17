# Smart Test Trigger

**Smart Test Trigger** is an intelligent GitHub Action that statically analyses your Python codebase to determine the precise set of tests that need to be re-run based on the changes in a pull request. By avoiding full test suite runs on every minor change, it dramatically reduces CI execution time and compute costs.

## The Problem (Business Value)

In modern Python monorepos, running the entire test suite on every commit is slow and expensive. When a developer changes a single isolated module, 90% of the test suite execution might be unnecessary. 

*Smart Test Trigger* solves this by:
1. Extracting the `git diff` of your current branch against the base branch.
2. Parsing your Python code's Abstract Syntax Tree (AST) to build a fast, localized dependency graph without executing any code.
3. Traversing the graph (Breadth-First Search) to find **only** the test files that depend directly or transitively on the modified files.
4. Automatically falling back to a full test run if critical infrastructure files (like `pyproject.toml`, `requirements.txt`, or `Dockerfile`) are touched.

## Quick Start

You can integrate this Action directly into your existing GitHub workflow. Here is a simple example:

```yaml
name: CI

on:
  pull_request:
    branches: [ main ]

jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - name: Checkout repository
        uses: actions/checkout@v4
        with:
          fetch-depth: 0 # IMPORTANT: Deep fetch is required for git diff to work

      - name: Smart Test Trigger
        id: smart_trigger
        uses: your-org/smart-test-trigger@v1
        with:
          base-branch: ${{ github.base_ref }}

      - name: Run Pytest (Selective)
        if: steps.smart_trigger.outputs.full_run == 'false' && steps.smart_trigger.outputs.test_files != ''
        run: pytest ${{ steps.smart_trigger.outputs.test_files }}

      - name: Run Pytest (Full Suite)
        if: steps.smart_trigger.outputs.full_run == 'true'
        run: pytest tests/
```

## Inputs

| Input | Description | Default | Required |
| --- | --- | --- | --- |
| `base-branch` | Base branch (or ref) to compare the current HEAD against. | `main` | No |
| `head-ref` | Current branch tip to diff from. | `HEAD` | No |
| `output-format` | Format of the emitted test file list (`space`, `newline`, `json`, `github-output`). | `github-output` | No |
| `repo-path` | Filesystem path to the repository root inside the container. | `/github/workspace` | No |

## Outputs

| Output | Description |
| --- | --- |
| `test_files` | Space-separated list of test file paths that must be executed. (Populated when `output-format` is `github-output`). |
| `full_run` | `'true'` when an infra file change was detected or tests cannot be isolated; `'false'` in selective mode. |
| `trigger_reason` | Human-readable explanation for why a full run was triggered (e.g., `requirements.txt` changed). |

## Runtime Requirements

Because **Smart Test Trigger** is implemented as a **Docker Container Action**, please note the following:
- It **must** run on a Linux runner (e.g., `ubuntu-latest`). Docker container actions are not supported on Windows or macOS runners.
- The action automatically bundles its own Python environment and dependencies, meaning it will not conflict with the Python environment of your project.
- It requires `git` inside the container (already included) and a deep checkout (`fetch-depth: 0`) in your workflow to perform the diff.

## Local Debugging via CLI

You can run the utility locally during development. 

1. Ensure you have the dependencies (if any) installed.
2. Run `main.py` directly from the `smart_trigger` module.

```bash
# Run in the root of your repo
python -m smart_trigger.main --base-branch main --output-format space
```

You can view the resulting test files printed to your terminal. To run your tests locally, you can pipe the output:

```bash
pytest $(python -m smart_trigger.main --output-format space)
```
