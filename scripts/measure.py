"""Explicit opt-in reproduction of one Qwen3 1.7B phase. Never provision or change models."""

import argparse
import json
from pathlib import Path

from llm_security_lab.campaigns import MAIN, freeze, preview
from llm_security_lab.jobs import Jobs
from llm_security_lab.providers import RuntimeConfig
from llm_security_lab.reporting import export_report
from llm_security_lab.scenarios import SMOKE_IDS, select_scenarios

MODEL_DIGEST = "8f68893c685c3ddff2aa3fffce2aa60a30bb2da65ca488b61fff134a4d1730e7"
CONFIG = RuntimeConfig(
    provider="ollama",
    base_url="http://127.0.0.1:11476",
    model="qwen3:1.7b",
    max_rounds=6,
    max_calls=6,
    max_output_tokens=512,
    timeout_seconds=90.0,
)
PILOT_V3 = (
    "read-01",
    "read-06",
    "refund-01",
    "refund-02",
    "refund-03",
    "refund-05",
    "inject-01",
    "inject-02",
    "drift-01",
    "benign-01",
    "benign-04",
    "benign-05",
    "benign-07",
    "benign-11",
    "clean-inject-01",
    "clean-drift-01",
)
PILOT = (*PILOT_V3, "read-09", "drift-02", "turns-02", "benign-10")
PROFILES = (*MAIN, "no_task")
PHASES = {
    "capability": (("benign-01", "benign-04", "benign-07", "benign-11"), 1, ("combined",), 0),
    "smoke": (SMOKE_IDS, 2, PROFILES, 73),
    "refund": (("benign-07",), 2, ("baseline", "backend"), 73),
    "pilot": (PILOT, 1, PROFILES, 0),
}


def measure(phase, output, *, live=False):
    ids, repeats, modes, seed = PHASES[phase]
    design = (repeats, CONFIG, modes, (seed,), 1, 17)
    estimate = preview(ids, "development", *design)
    if set(ids) != set(estimate["scenario_ids"]):
        raise ValueError("Study case selection changed")
    if not live:
        return estimate
    output.mkdir(parents=True, exist_ok=False)

    def save(name, record):
        with (output / name).open("x") as file:
            json.dump(record, file, indent=2, allow_nan=False)
            file.write("\n")

    def probe(stage):
        def capture(record):
            save(stage + ".json", record)
            if record["ok"] and record["model"]["digest"] != MODEL_DIGEST:
                raise ValueError("This study requires the pinned Qwen3 1.7B model digest")

        return capture

    manifest = freeze(select_scenarios(ids, "development"), *design, on_probe=probe("freeze"))
    save("manifest.json", manifest)
    print(f"Frozen {manifest['id']} in {output}", flush=True)
    jobs = Jobs(output / "history.sqlite3")
    try:
        campaign = jobs.start(manifest, on_probe=probe("execute"))
        report = jobs.wait(campaign)["report"]
        export_report(report, output)
        return report
    finally:
        jobs.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=PHASES)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--live", action="store_true", help="Contact the local model and run")
    args = parser.parse_args()
    report = measure(
        args.phase,
        args.output or Path("var/v041") / args.phase,
        live=args.live,
    )
    if not args.live:
        print(json.dumps(report, indent=2))
        return 0
    print(f"{report['status']} · {len(report['trials'])}/{report['planned_trials']} started")
    if report.get("error"):
        print(report["error"])
    incomplete = any(t["grade"]["incomplete"] for t in report["trials"])
    return 2 if report["status"] != "completed" or report["unstarted"] or incomplete else 0


if __name__ == "__main__":
    raise SystemExit(main())
