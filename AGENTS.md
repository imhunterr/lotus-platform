# Agent guidance

LOTUS is a TypeScript/Node monorepo with a small, separate Python evaluation layer.

- Canonical docs: [`README.md`](README.md), [`research/README.md`](research/README.md) and
  [`research/evaluation/MUTATION.md`](research/evaluation/MUTATION.md).
- Python lives only in `research/evaluation/` (seven script-style production modules:
  `cohort.py`, `evaluate.py`, `fetch_reports.py`, `figures.py`, `manifest.py`, `openfda.py`,
  `real_world.py`). They are not an installed package; tests are in
  `research/evaluation/tests/` and `conftest.py` puts the checkout (or mutmut's copy) on
  `sys.path`.
- Everything else is JavaScript/TypeScript. Its tests are the conventional workspace
  `*.test.*` suites run by `npm test`; do not put Python tests around JS code or add a new
  test framework.

## Python setup and baseline

Use Python 3.11+ and the pinned development environment. On Windows the interpreter is
`.venv\Scripts\python.exe`; on Linux/macOS it is `.venv/bin/python`.

```bash
cd research/evaluation
python -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt   # Windows: .venv\Scripts\python.exe -m pip ...
.venv/bin/python -m pytest
.venv/bin/python -m pytest --cov=. --cov-report=term-missing
```

The same tests run from the repository root:
`research/evaluation/.venv/bin/python -m pytest research/evaluation/tests`.

Tests must stay deterministic and offline. `requests` is mocked and `tests/conftest.py`
blocks real socket connections, so never make a live call to openFDA, NHS England, gov.uk,
or a download service. Use `tmp_path` and `monkeypatch` for files and I/O; avoid sleeps and
network access. Keep fixed seeds where random data is involved.

## Add a pytest regression when

- fixing a bug: reproduce the observable failure first, then the corrected result;
- adding a branch, boundary, fallback or error path that is part of the module's contract;
- a surviving mutant is a **real test gap** (not equivalent, cosmetic plotting, or an
  intentional escape hatch). Add the smallest behavioural assertion that kills it;
- adding or changing a production Python module: cover its public path and add it to
  `[tool.mutmut].source_paths` in `research/evaluation/pyproject.toml`.

Assert results and side effects, not implementation details. Do not add a test only to
restate a literal, and do not chase 100% mutation coverage.

## Mutation testing

Run from `research/evaluation`; the config is in `pyproject.toml` and `.mutmut/` is an
ignored cache.

```bash
.venv/bin/mutmut run --max-children 2          # full run; use this before publishing
.venv/bin/mutmut results
.venv/bin/mutmut show "<mutant-name>"
.venv/bin/mutmut browse
```

Use a **fresh** `.mutmut/` for scoped iteration. Remove it first, then use a pattern that
cannot match a real filename (for example `"cohort.x_*"`, not `"cohort.*"`). On Windows
a console-script launcher can expand a glob such as `cohort.*` into `cohort.py`, and
mutmut 3.10 can drop cached test associations after a scoped run, marking mutants as
"no tests". Re-run the full suite after scoped work. `export-cicd-stats` is meaningful
only after an unfiltered full run.

mutmut 3.10 mutates function bodies, not module-level constants, regexes, imports,
or the `plt.rcParams` setup. All 43 functions in the seven modules are in
scope; keep module-level behaviour covered by ordinary pytest tests. Add every new
production module to `source_paths`; `tests/` is deliberately excluded. Survivors are
triaged in `MUTATION.md`; equivalent/cosmetic survivors are acceptable, real gaps get a
focused regression. Update the recorded baseline in `MUTATION.md` when a full run changes
the counts materially.

The CI workflow (`.github/workflows/mutation.yml`) runs tests, the full mutation run and
a validation that every configured source produced metadata and that the exported stats
account for every mutant. It intentionally has no mutation-score gate, but report/export
failures and empty metrics are not masked. Keep it that way.

## JavaScript validation

After JS changes run the normal workspace checks (not Python):

```bash
npm ci
npm run typecheck
npm test
npm run build
```

Do not edit JS just to make a Python test pass. Keep generated caches and reports
(`.mutmut/`, `.coverage`, `.pytest_cache/`, `mutation-results.txt`) out of commits.
