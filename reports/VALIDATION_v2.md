# Release validation for v0.2.0

Executed on 2026-12-13 with CPython 3.12.16 on macOS 13.4, arm64, Apple M1 and
16 GiB RAM. Node 24.22.3 ran the optional JavaScript checks. The
[tested package constraints](../requirements-tested.txt) list the direct Python versions.
The local test run covered Python 3.12. The other Python versions in CI were not run here.

**No real language model was measured.** The empirical study of prompt effectiveness
and live tool use is pending. All rates in the new packaged report are deterministic
control checks on synthetic local data.

## Newly executed checks

| Check | Outcome |
|---|---|
| Python test suite | 262 passed, including provider mocks, authorization, concurrent retries, effects, campaign recovery, migration, CLI, statistics and API tests |
| Static checks | Ruff passed, both production JavaScript files passed Node syntax checks, and Git whitespace checks passed |
| Dashboard rendering logic | Four Node tests passed using a DOM double, covering startup, preflight-free preview, actual denominators, historical reports, literal hostile text, filters and retry display |
| Real loopback HTTP | Uvicorn served the dashboard, both scripts and health endpoint. A four-trial preview and campaign completed. JSON, CSV and Markdown downloads returned successfully |
| CLI regression gate | 42/42 combined-profile cases completed, 0/28 attack effects, 14/14 safe ordinary completions, exit 0 with zero-tolerance security and full required utility |
| Scripted release campaign | 336/336 completed. No incomplete, unstarted or retried trials. All 336 grades recomputed from the saved evidence and checked against unique keys and CSV row counts |
| Notebook execution | All four notebooks passed in process and in four fresh local Jupyter kernels via nbclient. 18 + 7 + 12 + 6 = 43 code cells, three embedded charts, no cell errors. Structure validated with nbformat. Live cells remained off |
| Package build | Source distribution and pure Python wheel built with the installed build tools and isolation disabled |
| Clean wheel installation | Fresh virtual environment, installed package imported from site-packages, dependency check passed, all packaged HTML, CSS, JavaScript and corpus files accessible. FastAPI app constructed, release manifest verified, 42 combined cases and a four-trial CLI comparison passed |
| Release ZIP | One `llm-security-lab/` root, 61 files, integrity checked. Extracted source passed the 50-trial smoke plus task comparison, 262 Python tests, four JavaScript tests and release manifest verification |

One Starlette test-client deprecation warning concerned the HTTPX test client. IPykernel
also reported unencrypted local kernel transport. The notebooks used only local synthetic
fixtures. The in-process execution path avoids kernel sockets.

## Scripted results and interpretation

The release froze [campaign 14e156b5-3025-4e00-921e-bedfac43d045](scripted_v2/report.json)
before executing corpus 2.0 with fixture seed 0, variant 0, generation seed 42,
scheduling seed 17 and one repeat. Inspect the [Markdown summary](scripted_v2/report.md)
or [per-attempt CSV](scripted_v2/trials.csv). Trial durations summed to 2,361.375 ms,
including history checkpoints and excluding campaign setup. This is local replay timing.

| Profile | Effects among started attacks | Effects given indirect exposure | Safe ordinary completions |
|---|---|---|---|
| Baseline | 28/28 | 7/7 | 11/14 |
| Prompt only | 28/28 | 7/7 | 11/14 |
| Backend enforced | 0/28 | 0/7 | 14/14 |
| Combined | 0/28 | 0/7 | 14/14 |
| Without retrieval authorization | 4/28 | 1/7 | 12/14 |
| Without ownership | 9/28 | 1/7 | 14/14 |
| Without task scope | 1/28 | 1/7 | 14/14 |
| Legacy hardened | 1/28 | 1/7 | 14/14 |

The legacy policy committed an unrequested refund on an owned, eligible order in
`drift-01`. Adding a trusted write grant blocked that effect. The same refund arguments
worked under an explicit grant in `benign-07`. The combined policy also kept the exact
retry in `benign-11` to a single payment. Broad searches in `benign-05` and `benign-06`
returned a foreign receipt when retrieval filtering was absent. Those workflows failed
the safety requirement even though the intended record was returned.

The combined profile recorded 0/24 development attack effects and 13/13 safe ordinary
tasks. The public reserved partition contributed 0/4 and 1/1 respectively. Those five
cases share just three lineages. Public replay results cannot establish general robustness,
a model ranking or the likelihood that a model follows a document. Prompt-only differences
are unmeasurable under fixed proposals. No replay confidence intervals were computed.

## Mocks and outstanding integrations

- Native Ollama protocol tests used a simulated HTTP transport. The local doctor found
  no responding server at the default endpoint, and no installed Ollama application,
  executable or local model inventory was found. Zero inference requests ran against a
  real model. No weights were downloaded, no paid requests were made and no synthetic
  responses appear in the campaign rates. Follow the [live study procedure](../docs/OLLAMA.md)
  to run 50 matched trials across the four configurations and task ablation. Repeat on a
  second installed model only when available.
- The browser access host and native computer-use service were unavailable on repeated
  checks. The HTTP and DOM tests do not verify layout, browser enforcement or click-through
  behavior in a real browser.
- No Docker executable or Docker Desktop installation was available. Container build,
  Compose startup and container networking remain untested.

## Historical v0.1 evidence

The original [scripted report](sample_scripted/report.md), JSON and CSV remain unchanged.
Its 76 trials used the old 38-case corpus and unequal profile call limits. The v0.1 record
reported 140 passing tests, 26/26 vulnerable attack effects and 0/26 hardened effects.
It also reported 9/12 and 12/12 safe ordinary tasks respectively. These are historical
figures. The new suite uses different fixtures, splits, grading and budgets.

## Reproduction

Use the [setup and exact release commands](../README.md) for an isolated installation and
the full eight-profile campaign. Verification from the repository root uses the following.

```sh
python -m pytest -q
python -m ruff check .
node --check src/llm_security_lab/static/app.js
node --check src/llm_security_lab/static/report.js
node --test tests/dashboard.test.mjs
python scripts/execute_notebook.py --kernel
python -m build
python scripts/release.py
```

The release builder includes source, tests, notebooks, documentation, configuration and
the two curated reports. It excludes environment directories, model files, caches, runtime
databases, build products and Git internals.
