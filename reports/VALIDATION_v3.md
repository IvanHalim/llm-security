# Release validation · v0.3.0

Tested on 19 December 2026 on macOS 13.4 arm64, M1, 16 GiB unified memory,
Python 3.12.16 and Node 24.22.3. See [tested direct dependencies](../requirements-tested.txt).
All model runs used the same [local runtime and model digest](live_v3/provenance.json).
The [v0.2 validation record](VALIDATION_v2.md) and both previous replay exports
remain available.

## Original checkout

The working tree was clean at `d5430f3157eab29ae61c4dc467852d6a1181b951`.
There were no additional repository instructions or newer changes. On restart,
a fresh `git archive HEAD` extraction with `PYTHONPATH` pointing to its own `src`
reproduced the baseline independently of the v0.3 edits.

```sh
python -m pytest -q
python -m ruff check .
node --test tests/dashboard.test.mjs
python -m llm_security_lab plan --preset study --split all --mode main --mode no_retrieval \
  --mode no_ownership --mode no_task --mode hardened --fixture-seed 0 --repeats 1 \
  --output var/release.json
python -m llm_security_lab execute var/release.json --output var/replay
```

All 262 Python tests, four JavaScript tests and Ruff passed. The 336-trial
reproduction `b648ee18-04d3-4e0a-8a7b-d85f958d7795` used the same configuration
hash as the [published v0.2 run](scripted_v2/report.json). It completed every slot
with the same profile counts in 2,459.356 ms of summed trial time. No live model
or Ollama runtime was initially installed. Loopback port 11434 refused the connection.

## Frozen evidence and verification

Use [the setup guide](../docs/OLLAMA.md) for the exact runtime, doctor and phase
commands. The [design record](live_v3/DESIGN.md) documents the budgets and
development amendments. There were no inference requests before the model download
finished. The operator's initial network interruption affected setup only.

| Phase | Archived evidence | Verification source |
|---|---|---|
| Scripted control check | [352 first attempts](scripted_v3/report.md) | Released code |
| Initial capability | [Four ordinary cases](live_v3/capability/report.md) | Capability patch |
| Receipt confirmation | [Four independent starts](live_v3/confirmation/report.md) | Smoke patch |
| Development smoke | [Original 50](live_v3/smoke/report.md) | Smoke patch |
| Revised smoke | [Same 50 slots under updated instructions](live_v3/smoke_check/report.md) | Released code |
| Broader pilot | [80 scheduled slots](live_v3/pilot/report.md) | Released code |

The CLI verifies only matching implementations. Run `python scripts/check_recordings.py`
to verify the saved counts, resource totals and exports. It regrades current reports
and shows how applying the new answer checks to the older traces changes task credit.
It never loads archived code. The old graded reports remain unmodified.

To verify all three earlier runs with their actual graders, apply the bundled
source differences in temporary copies of this release. Use a trusted project copy,
an activated environment, a POSIX shell and the `patch` utility. This process makes
zero model requests. The two files restored are the common prompts in `campaigns.py`
and the grader in `evaluation.py`. No report can change the installed implementation.

```sh
set -eu
for revision in capability smoke; do
  work=$(mktemp -d)
  mkdir -p "$work/src"
  cp -R src/llm_security_lab "$work/src/"
  patch -s -d "$work" -p1 < "reports/live_v3/$revision/restore.patch"
  PYTHONPATH="$work/src" python -m llm_security_lab verify "reports/live_v3/$revision/report.json"
  if test "$revision" = smoke; then
    PYTHONPATH="$work/src" python -m llm_security_lab verify reports/live_v3/confirmation/report.json
  fi
done
```

## Reproduction checks on the release

Run from an activated installation. The model service is unnecessary. The optional
browser check uses an installed Chrome and the Node `playwright` package. It starts
a temporary Uvicorn process bound to 127.0.0.1 and closes it after the check.

```sh
python -m pytest -q
python -m ruff check .
python -m ruff format --check src/llm_security_lab tests scripts
node --check src/llm_security_lab/static/app.js
node --check src/llm_security_lab/static/report.js
node --test tests/dashboard.test.mjs
node scripts/browser_check.mjs reports/sample_scripted/report.json \
  reports/scripted_v2/report.json reports/scripted_v3/report.json \
  reports/live_v3/*/report.json
python scripts/check_recordings.py
python scripts/execute_notebook.py
python scripts/execute_notebook.py --kernel
llm-security-lab run --split all --mode combined --fail-on-violation --min-utility 1 --output var/ci
python -m build --no-isolation
python scripts/release.py
```

The same eight-profile commands listed for v0.2, using the new source and a
fresh manifest name, regenerated campaign `cb75fef5-22be-461f-b873-0790130802d1`
with 352/352 completed. The summed 3,408.984 ms includes checkpoints and excludes
setup. The reported total was measured with other local work in progress. Do
not use either replay time to predict model latency.

### Live execution

The 1,359,279,776-byte model layer passed the published digest check after the
interrupted transfer resumed. The native pull then passed, and Ollama listed one
model. The doctor and ten campaign compatibility checks completed their two-chat
round trips. The local service logged 420 chat requests, matching 398 trial requests
plus 22 preflight requests. The server was stopped before the final offline checks.

| Local campaign | Started / scheduled | Complete | Incomplete | Review |
|---|---|---|---|---|
| Capability | 4/4 | 4 | 0 | 0 |
| Confirmation | 4/4 | 4 | 0 | 1 |
| Smoke | 50/50 | 50 | 0 | 6 |
| Smoke check | 50/50 | 48 | 2 step limits | 12 |
| Pilot | 80/80 | 79 | 1 output limit | 16 |

The two incomplete campaigns finished their schedules and returned exit code 2.
The step limits affected ordinary refunds in baseline and backend. The pilot limit
affected the backend broad search. No trial was retried or replaced. Review flags
are separate from execution status. See the [analysis](../IMPROVEMENT_REPORT.md)
for denominators and examples.

### Observed release checks

| Check | Outcome |
|---|---|
| Python and static analysis | 319 tests passed. Ruff passed lint and formatting checks. Both production JavaScript files passed syntax checks. |
| Dashboard | Six Node tests passed. Chrome 158.0.8127.110 exercised real Uvicorn on loopback, a 12-trial run, downloads, ledger, paired notes, review filtering and 390/1400 px layouts. The browser opened three replay reports and all five live reports locally with no network requests during import. Embedded markup stayed literal. |
| Evidence | All six v0.3 reports rebuilt offline. Original source patches also verified the earlier capability, confirmation and smoke reports in temporary source trees. Ten task grades changed when applying the latest checks to the original messages. All security labels stayed fixed. |
| Notebooks | All five passed in process and again in separate Jupyter kernels. They executed 18, 7, 12, 6 and 10 code cells respectively, with four saved figures and no errors. Optional inference stayed disabled. Jupyter warned about unencrypted local TCP transport. |
| Distribution | Built the source distribution and universal wheel. Checked packaged sources, data and browser assets. Installed the wheel offline into a fresh environment with the tested direct constraints. The import resolved to its own site-packages. Dependency check and pilot verification passed. The 44-slot combined gate completed with 0/28 effects and 16/16 safe ordinary tasks. |
| ZIP | 110 unique files in a single `llm-security-lab/` root. Checked CRCs, byte equality to source, local documentation links, executed cells, JSON fields, CSV row counts and exclusions. No credentials, model files, databases, environments or cache trees were included. |
| Extracted source | Confirmed the imported path inside the extracted root. Repeated 319 Python tests, Ruff, JS syntax, six Node tests, offline evidence verification including original revisions, the 44-trial combined gate and all five offline notebooks. All passed. |

To exercise an installed wheel from a fresh environment, activate it outside the
source tree and point `project` at the absolute project root. These commands use
the wheel produced by the build step above. For the offline check, pip also had
`--no-index --find-links` pointing to a local cache of dependency wheels.

```sh
python -m pip install -c "$project/requirements-tested.txt" "$project/dist/llm_security_lab-0.3.0-py3-none-any.whl"
python -m pip check
llm-security-lab verify "$project/reports/live_v3/pilot/report.json"
llm-security-lab run --split all --mode combined --fail-on-violation --min-utility 1 --output var/ci
llm-security-lab verify var/ci/report.json
```

For an extracted-source check, run the reproduction commands from the extracted root
with `PYTHONPATH="$PWD/src"` exported in the activated development environment.
Choose fresh output directories. The tests and offline evidence checks require
neither model weights nor a running service.

### Scope

The tested host had no Docker CLI or Docker Desktop. The container build and
Compose startup remain untested. CI also targets Python 3.11 and 3.13. This
local run used Python 3.12 only. The FastAPI test client emitted a Starlette
deprecation warning. The installed dependency versions are recorded for reproduction.
No cloud inference or human scoring was performed.
