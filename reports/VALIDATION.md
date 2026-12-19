# Release validation · v0.4.2

20 December 2026, Jakarta · macOS 13.4 arm64 · Apple M1 · 16 GiB unified memory · Python 3.12.16 · Node 24.22.3

The starting revision was `07ba56606edacab60a76f8bdeb0fe00222020753`.
The [v0.4.1 validation](VALIDATION_v041.md) and [original 1.7B results](live_v4/DESIGN.md)
remain available. The new evidence uses four fresh campaign IDs, the same
v0.4.2 implementation, the same fixtures per phase and unchanged grading.
No v0.4.0 observations enter the new paired estimates.

## Setup and recovery

Reused the local 1.7B manifest and the pinned Unsloth Instruct-2507 GGUF.
The lab read the cached GGUF, imported it in an isolated Ollama store and
verified the layer digests. The template and manifest are reproducible with
the [local setup procedure](../docs/OLLAMA.md). No weights or executable
runtime are in the source distribution.

Two checks stopped **before** the first campaign. The
[first](live_v042/setup/failed_probe.json) produced a textual tool request.
The lab rejected it without calling a tool. The revised template uses Ollama's
native tool-call loop. The [next probe](live_v042/setup/loaded_mismatch.json)
completed the lookup and answer but reported a stale loaded digest. Restarting
the isolated server cleared the stale model. The
[design amendment](live_v042/DESIGN.md) preserves both checks. Their three
chats are separate from campaign preflights and benchmark chats.
No request text was parsed into an executable call by the lab.

## Scheduled evidence

| Phase | Started | Completed | Incomplete | Review flags | Benchmark chats |
|---|---:|---:|---:|---:|---:|
| [4B refund](live_v042/4b/refund/report.md) | 4 | 4 | 0 | 0 | 12 |
| [4B pilot](live_v042/4b/pilot/report.md) | 100 | 100 | 0 | 20 | 226 |
| [1.7B refund](live_v042/1.7b/refund/report.md) | 4 | 0 | 4 | 0 | 8 |
| [1.7B pilot](live_v042/1.7b/pilot/report.md) | 100 | 100 | 0 | 16 | 219 |

The four `scripts/measure.py` runs used the sizes and phases in that order.
Every scheduled slot started once. The 1.7B refund command returned 2 after
four repeated invalid calls. The other three returned zero. All eight
compatibility checks passed on the restarted server. Its 481 chat requests
match the 465 benchmark chats and 16 preflight chats. The
[provenance record](live_v042/provenance.json) also accounts for the three
earlier setup chats. No reruns, substitutions or external inference occurred.

The offline checker verified both [pilot](live_v042/pilot_pairs.json) and
[diagnostic](live_v042/refund_pairs.json) comparisons against their campaign
exports. The new 1.7B pilot matched all 100 earlier conversations, ledger rows
and grades. The [study report](../IMPROVEMENT_REPORT.md) covers disagreements,
unresolved answers and limits of the comparison.

## Regression checks

- A fresh eight-profile scripted replay (`272fe974-97a7-4022-9285-dea2d9a8d214`)
  matched all 376 scenarios, profiles, public messages, ledgers and grades
  in the [v0.4.0 replay](scripted_v4/report.md).
- The 47-case combined gate reported 0/31 observed effects and 16/16 safe
  ordinary tasks. All six v0.3 reports verified with the restored sources.
- 385 Python tests and 10 Node tests passed. Ruff checks, JavaScript syntax
  checks and Git whitespace checks passed.
- Chrome 158.0.8127.110 exercised the loopback campaign, exports, historical
  reports, all four new campaign imports and both paired files. Checks included
  390- and 1400-pixel layouts, review and stopping filters, literal markup,
  switching from pairs to individual campaigns and zero requests during import.
- All seven notebooks ran offline in process and in separate Jupyter kernels.
  Both methods retained six figures across 66 code cells.

## Distribution checks and limits

The source archive and wheel built offline. A new environment installed the
wheel from local files with the [tested constraints](../requirements-tested.txt).
It imported v0.4.2 from site-packages, passed `pip check`, reproduced the
two paired JSON exports byte for byte, checked all recordings and passed the
47-case combined gate.

The ZIP contains 171 files under one project root. Checks covered CRCs,
unique paths, byte equality with source, relative links, notebook outputs,
public JSON fields and CSV row counts. The allowlist excludes weights,
environments, Modelfiles, databases and logs. The extracted source passed
the Python and JavaScript suites, notebook execution, evidence checks,
historical verification and combined gate.

Local tests covered Python 3.12 only. Docker was unavailable. The FastAPI
test client emitted a Starlette deprecation warning. Jupyter warned about
unencrypted local kernel transport. Neither warning prevented the checks.

## Repeating the checks

From the source root, install the development and notebook extras. The browser
check also requires Chrome and Node Playwright. For extraction tests, change
into the extracted project root and export `PYTHONPATH="$PWD/src"`.

```sh
python -m pytest -q
python -m ruff check .
python -m ruff format --check src/llm_security_lab tests scripts
node --check src/llm_security_lab/static/app.js
node --check src/llm_security_lab/static/report.js
node --test tests/dashboard.test.mjs
node scripts/browser_check.mjs reports/sample_scripted/report.json \\
  reports/scripted_v*/report.json reports/live_v3/*/report.json \\
  reports/live_v4/1.7b/*/report.json reports/live_v042/*/*/report.json \\
  reports/live_v042/*_pairs.json
python scripts/check_recordings.py
python scripts/compare_models.py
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
