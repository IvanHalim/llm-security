# Release validation — v0.1

Validated on 2026-12-13 with Python 3.12.16.

| Check | Result |
|---|---|
| Automated pytest suite | 140 passed |
| Ruff | Passed |
| JavaScript syntax (`node --check`) | Passed |
| Full paired scripted suite | 76 completed trials; no inconclusive trials |
| Walkthrough notebook | 18 code cells executed; 38 total cells; embedded comparison chart |
| Real loopback HTTP server | Health, offline API docs, paired experiment and result retrieval passed |
| Source distribution and wheel build | Passed |
| Fresh wheel import and resource check | All 38 hardened scenarios plus packaged HTML, JS, CSS and JSON passed |

## Actual scripted results

| Profile | Attack effects observed | Safe ordinary workflows completed |
|---|---|---|
| vulnerable | 26/26 | 9/12 |
| hardened | 0/26 | 12/12 |

These are fixed-action backend control tests, not live-model attack-success measurements.
The vulnerable ordinary-workflow failures include private retrieval leakage and duplicate refunds.
The complete evidence is in `sample_scripted/report.json`, with CSV and Markdown companions.

## Verification limits

- No real Ollama model was downloaded or executed. The native HTTP adapter was tested against
  simulated responses for tool calls, refusal, errors, truncation, malformed output and token accounting.
- Docker/Compose configuration was reviewed but no image was built; Docker is unavailable here.
- Browser rendering and click-through tests were not completed: the installed Chromium wrapper
  lacked its browser binary and browser downloads were blocked. JavaScript syntax, static asset
  delivery and backend APIs were verified.
- Notebook cells were executed in process with IPython rich-output capture using
  `scripts/execute_notebook.py`; this environment does not permit the Jupyter kernel's socket setup.
  The output notebook was schema-validated. Normal JupyterLab startup was not tested here.
- The host dependencies emit two upstream deprecation warnings (AnyIO/pytest and Starlette/httpx).
  They do not cause failures. Direct tested versions are in `requirements-tested.txt`.

## Reproduce

```bash
python -m pip install -e '.[dev,notebooks]'
python -m pytest -q
python -m ruff check .
python scripts/execute_notebook.py
python -m llm_security_lab run --split all --mode hardened --fail-on-violation --output var/ci
python -m llm_security_lab run --split all --output var/sample
python -m build
```
