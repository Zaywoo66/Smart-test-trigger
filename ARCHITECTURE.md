# ARCHITECTURE.md — Smart Test Trigger

## 1. Overview

**Smart Test Trigger** is a zero-dependency CLI utility that computes the
minimal set of Python test files that must be re-executed after a given set
of source changes. It is designed to run inside GitHub Actions (or any
POSIX-compatible CI environment) and integrates with `pytest` via its
space-separated output format.

The core thesis: in any sufficiently large Python codebase, re-running the
entire test suite on every commit is wasteful. By modelling the codebase as a
directed dependency graph, it is possible to identify—with high confidence—
which tests are actually sensitive to a given change and which are not.

---

## 2. Program Execution Flow

```
CLI invocation (main.py)
        │
        ├─► [Step 1] parse_imports(repo_root)          ← ast_parser.py
        │         Walk all .py files, run ast.parse(),
        │         extract Import / ImportFrom nodes,
        │         resolve to repo-relative paths.
        │         Result: ImportMap { file → {imported files} }
        │
        ├─► [Step 2] build_reverse_graph(import_map)   ← graph_builder.py
        │         Invert edges: ImportMap stores A→B;
        │         ReverseDependencyGraph stores B→A.
        │         "If B changes, A must be checked."
        │
        ├─► [Step 3] get_changed_files(base, head)     ← git_utils.py
        │         subprocess → git diff --name-only base...head
        │         Filter .py files.
        │         Check for infra files → full_run flag.
        │
        ├─► [Step 4a] INFRA CHANGE detected?
        │         YES → get_all_test_files(graph)
        │               emit all tests, full_run=true, exit 0
        │
        └─► [Step 4b] SELECTIVE MODE
                  find_affected_tests(changed_files, graph)
                        BFS from each changed file over reverse edges
                        collect all reachable nodes
                        filter: name starts with test_ OR inside tests/ dir
                  emit sorted test file list, full_run=false, exit 0
```

---

## 3. Module Responsibilities

### `git_utils.py`

| Function | Purpose |
|---|---|
| `get_changed_files()` | Runs `git diff --name-only base...head`. Returns `DiffResult`. |
| `_is_infra_file()` | Pattern-matches against `INFRA_TRIGGER_FILES` frozenset. |
| `_run_git()` | Thin subprocess wrapper with stderr capture. |

**Three-dot vs two-dot diff:**  
Uses `base...head` (three-dot) by default, which diffs from the common
ancestor of the two refs rather than the tip of `base`. This matches the
semantics of a GitHub Pull Request diff. Falls back to two-dot on failure
(shallow clones, detached HEAD scenarios).

**Conservative fallback:**  
Any `subprocess.CalledProcessError` from git causes the function to return
`full_run_required=True`. Failing closed (running all tests) is always
preferable to silently skipping tests that should have run.

---

### `ast_parser.py`

| Function | Purpose |
|---|---|
| `parse_imports()` | Entry point; walks repo, delegates to `_ImportVisitor`. |
| `_ImportVisitor` | `ast.NodeVisitor` subclass; handles `Import` and `ImportFrom` nodes. |
| `_module_to_path()` | Resolves dotted module name to a `.py` file path. |
| `_resolve_relative_import()` | Handles `from . import x` style relative imports. |

**Why `ast.parse()` and not `importlib`?**  
`importlib` executes module-level code as a side effect of import. Running
untrusted code is a security risk and can produce false positives from
modules with environment-dependent initialisation. `ast.parse()` is a pure
syntax operation: it constructs an in-memory tree without evaluating
anything.

**Resolution strategy (two-pass):**
1. Look for the module file relative to the importing file's directory
   (intra-package import).
2. Look relative to the repo root (top-level or `src/`-layout import).

Files not found by either strategy (third-party packages from `site-packages`)
produce no edge in the graph. This is correct behaviour: third-party packages
cannot be test targets within the repository.

---

### `graph_builder.py`

| Function | Purpose |
|---|---|
| `build_reverse_graph()` | Inverts `ImportMap` into `ReverseDependencyGraph`. |
| `find_affected_tests()` | BFS from changed files; filters result to tests. |
| `get_all_test_files()` | Returns all test nodes in the graph (full-run helper). |
| `_is_test_file()` | Classifies a file as a test by name prefix or directory. |

**Why reverse edges?**  
The question being answered is: *"Which files depend on X?"* — not
*"What does X depend on?"* Storing reverse edges makes this query
an O(1) adjacency lookup per node rather than a full graph scan.

**Why BFS and not DFS?**  
Both yield equivalent sets for reachability. BFS was chosen because:
- It processes nodes level by level, giving a natural notion of "distance
  from the change" (useful for future ranking/prioritisation features).
- It is iterative (uses `collections.deque`), so it cannot hit Python's
  recursion limit on deep dependency chains — a real concern in large
  monorepos.
- It is easier to reason about and debug than recursive DFS.

---

### `main.py`

Orchestrates the three modules above. The pipeline is linear:

```
parse_imports → build_reverse_graph → get_changed_files → find_affected_tests → emit
```

Output is sent to one of four channels via `--output-format`:

| Format | Use case |
|---|---|
| `space` (default) | `pytest $(smart-trigger --base-branch main)` |
| `newline` | Shell scripts that iterate line-by-line |
| `json` | Machine-readable; downstream tools, dashboards |
| `github-output` | Native GitHub Actions step output via `$GITHUB_OUTPUT` |

---

## 4. Known Limitations (Edge Cases)

### 4.1 Dynamic Imports (`importlib`, `__import__`, `eval`)

**Problem:** Code such as:
```python
module = importlib.import_module(f"plugins.{name}")
```
produces no `Import` or `ImportFrom` AST node. The dependency is invisible
to the static analyser.

**Impact:** A change to `plugins/my_plugin.py` will not propagate to the
caller via the graph. Tests covering that caller may be silently skipped.

**Mitigation (current):** None. Documented as a known limitation.  
**Mitigation (v2):** Detect calls to `importlib.import_module` and
`__import__` at the AST level. For string-literal arguments, resolve
statically. For dynamic arguments, conservatively mark the calling module
as depending on the entire `plugins/` package (wildcard edge).

---

### 4.2 Cyclic Dependencies

**Problem:** Python permits circular imports (e.g. `A` imports `B`, `B`
imports `A`) provided they are structured carefully. The reverse graph may
contain cycles.

**Impact on current implementation:** BFS is protected by the `visited` set,
so cycles do not cause infinite loops. However, a cycle means every node in
the cycle is considered affected whenever any node in the cycle changes —
which may be overly conservative.

**Impact in practice:** Cyclic imports are a code-smell and should be avoided.
The tool's conservatism here is acceptable for MVP.

**Mitigation (v2):** Detect SCCs (Strongly Connected Components) using
Tarjan's or Kosaraju's algorithm. Treat each SCC as a single meta-node for
impact analysis, and report cycles as warnings to encourage refactoring.

---

### 4.3 Import Aliases and `__all__` Re-exports

**Problem:** Patterns like:
```python
# utils/__init__.py
from .helpers import format_date   # re-export
```
create an indirect dependency: code that writes `from utils import format_date`
depends on `utils/helpers.py`, but the AST edge recorded is only
`caller → utils/__init__.py`. A change to `helpers.py` does not propagate
to the caller through the graph.

**Mitigation (current):** The `__init__.py` of the package *does* record a
dependency on `helpers.py`. BFS will reach callers of `__init__.py` when
`helpers.py` changes, because:
- `helpers.py` change → `__init__.py` is a dependent → caller is a dependent.

This works correctly as long as the intermediate `__init__.py` edge is
recorded — which it is, because `ast_parser` scans every file including
`__init__.py`.

---

### 4.4 Non-standard Project Layouts

**Problem:** Projects using `src/` layouts, namespace packages (PEP 420),
or `PYTHONPATH` manipulation may require resolution paths beyond the two
strategies currently implemented.

**Mitigation (v2):** Accept a `--src-root` flag to specify additional import
resolution anchors. Alternatively, parse `pyproject.toml` / `setup.cfg` to
detect `packages` / `package_dir` declarations automatically.

---

### 4.5 Generated or Compiled Code

**Problem:** Auto-generated `.py` files (e.g. protobuf stubs, SQLAlchemy
migrations, OpenAPI clients) may have unusual import structures or be
regenerated on every build, causing false positives.

**Mitigation (v2):** Support an `--exclude-dirs` / `--exclude-patterns` flag
(partially implemented: `--exclude-dirs` is already available) and a
`.smarttriggerignore` file analogous to `.gitignore`.

---

### 4.6 Test Parametrisation and Markers

**Problem:** The tool identifies *test files* but not individual *test
functions*. If only one parametrised case is affected, the entire file is
still emitted.

**Mitigation (v2):** Integrate with pytest's collection API (`--collect-only`)
to map function-level changes to individual test node IDs
(e.g. `tests/test_math.py::test_add[case1]`).

---

## 5. Enterprise Scaling Roadmap

### Phase 1 — Accuracy (immediate next steps)

| Item | Description |
|---|---|
| `importlib` detection | AST-level heuristic for dynamic imports |
| SCC analysis | Collapse cycles, report as warnings |
| `--src-root` flag | Multi-root import resolution |
| `.smarttriggerignore` | Exclusion patterns for generated code |

### Phase 2 — Performance

| Item | Description |
|---|---|
| Incremental graph cache | Persist `ImportMap` + graph to a JSON/SQLite file; recompute only changed files on the next run |
| Parallel AST parsing | `concurrent.futures.ProcessPoolExecutor` for large repos (>10k files) |
| Pre-commit hook | Run analysis locally before push to give developers instant feedback |

### Phase 3 — Observability

| Item | Description |
|---|---|
| Structured JSON logs | Machine-parseable audit trail for each CI run |
| Dashboard | Web UI showing per-PR test coverage impact over time |
| Prometheus metrics | `tests_skipped_total`, `full_run_triggered_total`, `analysis_duration_seconds` |
| Slack/Teams notifications | Alert on full-run triggers with reason |

### Phase 4 — Language Expansion

| Item | Description |
|---|---|
| TypeScript/JavaScript | Parse ES module `import` statements via `esprima` or `@babel/parser` |
| Java/Kotlin | Parse `import` declarations; integrate with Gradle task graph |
| Go | Parse `import` blocks; integrate with `go test ./...` target selection |
| Universal adapter | Abstract `LanguageParser` interface so new languages are plug-in modules |

### Phase 5 — Enterprise Integration

| Item | Description |
|---|---|
| Bazel / Buck2 integration | Replace ad-hoc graph with build system's own dependency graph for polyglot monorepos |
| Test result caching | Cross-reference with pytest-cache / Bazel remote cache to skip tests whose inputs haven't changed even if a file was modified |
| RBAC / audit log | Multi-team monorepos need access control over trigger configuration |
| SaaS offering | Hosted service with GitHub App, webhook-based triggering, and per-org analytics |

---

## 6. Security Considerations

- **No code execution:** `ast.parse()` is the only code-analysis operation.
  The tool never imports or runs project code.
- **No network access:** All operations are local filesystem + git.
- **Subprocess hardening:** `git` is invoked with an explicit argument list
  (no shell interpolation), preventing command injection via branch names.
  `check=True` ensures non-zero exit codes raise an exception rather than
  being silently swallowed.
- **Encoding safety:** Files are read with `errors="replace"` to prevent a
  single malformed file from aborting the entire analysis.
