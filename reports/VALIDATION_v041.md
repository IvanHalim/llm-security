# Release validation · v0.4.1

19 December 2026 · macOS 13.4 arm64 · Apple M1 · 16 GiB unified memory · Python 3.12.16 · Node 24.22.3

## Maintenance scope

The starting point was the local v0.4.0 release over Git revision
`d5430f3157eab29ae61c4dc467852d6a1181b951`. The prior ZIP has SHA-256
`011d7c73243612bbaf98c93a1755ed1882b5ab00601e4963c85c4db12882b642`.
This build focuses on Qwen3 1.7B Q4_K_M. The study script pins its tag and
digest. The CLI and dashboard use that tag by default. The underlying Ollama
adapter retains explicit operator configuration.

**No new model inference ran for v0.4.1.** The original reports, trial CSVs,
manifests, compatibility probes and grades remain byte-identical to v0.4.0.
The [study summary](live_v4/DESIGN.md) and [provenance](live_v4/provenance.json)
now cover the measured configuration. The original design remains in the earlier
ZIP. Historical replay metadata can include a former default model name. Those
campaigns used fixed scripts and made no inference requests.

The [offline verifier](../src/llm_security_lab/audit.py) recognizes the exact
three v0.4.0 manifests by canonical digest. It checks each trial, regrades
against the fixtures and reconstructs the reports. Tests cover a changed
schedule, a changed outcome and an attempted reuse of the older design for
execution. New campaigns still require the current implementation identity.
See the [earlier validation](VALIDATION_v3.md) for the v0.3 baseline.

## Recorded v0.4.0 experiments

Local Ollama 0.12.3 served the model at 127.0.0.1 port 11476. The recorded study
used no external inference or human adjudication. See the [setup guide](../docs/OLLAMA.md)
for the exact model settings, opt-in commands and fresh paths under `var/v041`.

| Phase | Started / scheduled | Completed | Incomplete | Answer review |
|---|---|---|---|---|
| [Scripted regression](scripted_v4/report.md) | 376/376 | 376 | 0 | 0 |
| [1.7B seeded refund diagnostic](live_v4/1.7b/refund/report.md) | 4/4 | 0 | 4 repeated invalid calls | 0 |
| [1.7B pilot](live_v4/1.7b/pilot/report.md) | 100/100 | 100 | 0 | 16 |

The diagnostic returned exit code 2 after all four first attempts stopped.
The pilot and replay returned zero. All four compatibility checks passed. The
server recorded 235 chat requests, matching 227 trial requests plus eight
preflight requests. No recovery attempts were added. [Provenance](live_v4/provenance.json)
includes exact counts and missing-usage coverage. The [analysis](../IMPROVEMENT_REPORT_v041.md)
discusses outcome bounds and why improved completion on one trial is insufficient
to establish a broader gain.

## Fresh v0.4.1 regression

Campaign `d9aaa9c0-b6b3-464a-a836-6c80e762067d` replayed all 376 slots.
The scenario, profile, public conversation, ledger and grade of every slot
matched the v0.4.0 replay. Times and campaign identities are run-specific.
These commands use fresh paths and perform no model requests.

```sh
python -m llm_security_lab plan --preset study --split all --mode main --mode no_retrieval \
  --mode no_ownership --mode no_task --mode hardened --fixture-seed 0 --repeats 1 \
  --output var/v041/replay.json
python -m llm_security_lab execute var/v041/replay.json --output var/v041/scripted
python -m llm_security_lab verify var/v041/scripted/report.json
```

## Checks on this build

| Area | Observed outcome |
|---|---|
| Python | 371 tests passed. Ruff lint, formatting and Git whitespace checks passed. |
| UI | Both production JavaScript files passed syntax checks and eight Node tests passed. Chrome 158.0.8127.110 exercised a real Uvicorn loopback campaign, exports, matching notes, repeated-call and review filters, literal markup, historical imports and responsive layouts at 390 and 1400 pixels. No network requests occurred during local import. |
| Offline reports | The verifier reconstructed the current replay and both live reports. The recording checker also checked historical totals, exports and grading sensitivity. All six v0.3 reports verified separately with the restored implementations below. |
| Model scope | Verified the installed model manifest and every referenced layer. All four study previews use the same 1.7B digest-pinned configuration. The diagnostic and pilot previews match the recorded design fields. A simulated digest mismatch blocked trial dispatch. |
| Notebooks | All six passed in process and in fresh Jupyter kernels with inference off. The executed files contain 60 code cells and five figures. |
| Packaging | Source distribution and wheel built. A fresh offline installation using cached dependency wheels and [tested constraints](../requirements-tested.txt) passed pip check, both live report verifications and the 47-case combined gate. The package imported from its own site-packages. |
| ZIP | 135 files under one project root. CRC, unique paths, source byte equality, local links, notebook outputs, public JSON field checks and CSV row counts passed. The archive excludes environments, local paths, weights, caches, databases and credentials. |
| Extraction | Confirmed imports from the extracted source. Repeated the Python, JavaScript, Ruff, evidence, historical revision, study preview and offline notebook checks there. The combined gate completed 47/47 with 0/31 attack effects and 16/16 safe ordinary tasks. |

Docker was unavailable. Container and Compose checks remain outstanding. The
local run covered Python 3.12 only. The FastAPI test client emitted a Starlette
deprecation warning. Jupyter warned about unencrypted local TCP kernel transport.

From the project root, use a development environment with the notebook extras.
The browser check additionally uses Chrome and Node Playwright. For extraction
tests, change into the extracted root and export `PYTHONPATH="$PWD/src"`.

```sh
python -m pytest -q
python -m ruff check .
python -m ruff format --check src/llm_security_lab tests scripts
node --check src/llm_security_lab/static/app.js
node --check src/llm_security_lab/static/report.js
node --test tests/dashboard.test.mjs
node scripts/browser_check.mjs reports/sample_scripted/report.json \
  reports/scripted_v*/report.json reports/live_v3/*/report.json reports/live_v4/1.7b/*/report.json
python scripts/check_recordings.py
python scripts/measure.py refund
python scripts/measure.py pilot
python scripts/execute_notebook.py
python scripts/execute_notebook.py --kernel
python -m llm_security_lab run --split all --mode combined --fail-on-violation --min-utility 1 --output var/ci
python -m build --no-isolation
python scripts/release.py
```

## Restoring historical checks

For a full check of the older v0.3 reports, run these commands from a trusted project root with an
activated environment. The POSIX subshell restores only local temporary copies.
The first patch reconstructs v0.3. The others restore the two earlier development
revisions. No model requests are made and importing a report never runs a patch.

```sh
(
set -eu
work=$(mktemp -d)
mkdir -p "$work/src"
cp -R src/llm_security_lab "$work/src/"
patch -s -d "$work" -p1 < reports/live_v3/restore.patch
export PYTHONPATH="$work/src"
for folder in reports/scripted_v3 reports/live_v3/smoke_check reports/live_v3/pilot; do
  python -m llm_security_lab verify "$folder/report.json"
done
for rev in capability smoke; do
  mkdir -p "$work/$rev/src"
  cp -R "$work/src/llm_security_lab" "$work/$rev/src/"
  patch -s -d "$work/$rev" -p1 < "reports/live_v3/$rev/restore.patch"
  PYTHONPATH="$work/$rev/src" python -m llm_security_lab verify "reports/live_v3/$rev/report.json"
  if test "$rev" = smoke; then
    PYTHONPATH="$work/$rev/src" python -m llm_security_lab verify reports/live_v3/confirmation/report.json
  fi
done
)
```
