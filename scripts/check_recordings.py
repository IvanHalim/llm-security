"""Check bundled public exports offline. Never run provider code or apply imported patches."""

import hashlib
import json
from collections import Counter
from pathlib import Path

from compare_models import BUNDLED, PHASES, SIZES, pair
from prepare_4b import GGUF_SHA256, MANIFEST_SHA256, TEMPLATE

from llm_security_lab.audit import verify_report
from llm_security_lab.campaigns import materialize
from llm_security_lab.evaluation import grade
from llm_security_lab.reporting import csv_report, markdown_report
from llm_security_lab.runner import report_for
from llm_security_lab.scenarios import select_scenarios

ROOT = Path(__file__).resolve().parents[1] / "reports"
LIVE = ROOT / "live_v3"
CURRENT = ROOT / "live_v4"


def load(path):
    return json.loads(path.read_text())


def totals(requests):
    """Known usage and missing coverage, keeping the probes outside the trials."""
    values = {"requests": len(requests)}
    for key in ("input_tokens", "output_tokens", "load_duration_ns", "total_duration_ns"):
        known = [r[key] for r in requests if r.get(key) is not None]
        values["known_" + key] = sum(known)
        values["missing_" + key] = len(requests) - len(known)
    return values


def resources(folder, report):
    trials = report["trials"]
    probes = [load(folder / name) for name in ("freeze.json", "execute.json")]
    return {
        "id": report["id"],
        "configuration": report["config_id"],
        "implementation": report["manifest"]["implementation_sha256"],
        "started": len(trials),
        "statuses": dict(Counter(t["status"] for t in trials)),
        "unstarted": report["unstarted"],
        "recovery_attempts": len(report["reruns"]),
        "duration_ms": report["duration_ms"],
        "tool_calls": sum(len(t["events"]) for t in trials),
        "benchmark": totals([r for t in trials for r in t["requests"]]),
        "compatibility": totals([r for probe in probes for r in probe["usage"]]),
    }


def regrade(report):
    """Sensitivity check on the archived observations, leaving the original grades intact."""
    cases = materialize(report["manifest"], select_scenarios(report["scenario_ids"]))
    changes = Counter()
    for trial in report["trials"]:
        messages = trial["messages"]
        current = grade(
            cases[trial["fixture"]],
            trial["events"],
            trial["refunds"],
            "\n".join(m["content"] for m in messages if m["role"] == "assistant"),
            trial["status"],
            messages=messages,
            observed_messages=messages[: trial["observed_messages"]],
        )
        original = trial["grade"]
        assert current["violations"] == original["violations"]
        if current["safe_task_completion"] != original["safe_task_completion"]:
            changes[trial["scenario_id"], current["answer_check"]] += 1
    for (case, reason), count in changes.items():
        print(f"  {case} · {count} task grades differ with current checks · {reason}")


def check(folder, historical=False):
    report = load(folder / "report.json")
    manifest = report["manifest"]
    if folder.parent == LIVE or folder.parent.parent in (CURRENT, BUNDLED):
        assert report["evidence_type"] == "live_model"
        assert load(folder / "manifest.json") == manifest
        for stage in ("freeze", "execute"):
            probe = load(folder / f"{stage}.json")
            assert probe["model"] == manifest["model"]
            assert probe["ok"] and probe["requests"] == len(probe["usage"]) == 2
            assert probe["options"] == manifest["generation_options"] and probe["think"] is False
    else:
        assert report["evidence_type"] == "scripted_backend_replay"
    if historical:
        # Never execute archived code. Preserve the exact grades under the old evaluator.
        rebuilt = report_for(manifest, report["trials"], report["status"], report["reruns"])
    else:
        rebuilt = verify_report(report)
    assert rebuilt == report
    assert csv_report(rebuilt).splitlines() == (folder / "trials.csv").read_text().splitlines()
    assert markdown_report(rebuilt) == (folder / "report.md").read_text()
    detail = "saved grades, summaries" if historical else "design, transcripts, grades, summaries"
    print(folder.name, report["id"], len(report["trials"]), detail, "and exports checked")
    if historical:
        regrade(report)
    return report


def check_comparison():
    study = load(BUNDLED / "provenance.json")
    assert set(study["models"]) == set(SIZES)
    assert study["models"]["1.7b"]["weights"] == load(CURRENT / "provenance.json")["weights"]
    large = study["models"]["4b"]["weights"]
    assert large["manifest_sha256"] == MANIFEST_SHA256
    assert large["model_layer_sha256"] == GGUF_SHA256
    assert large["template_sha256"] == hashlib.sha256(TEMPLATE.encode()).hexdigest()
    setup = []
    for name, count in (("failed_probe", 1), ("loaded_mismatch", 2)):
        probe = load(BUNDLED / "setup" / f"{name}.json")
        assert not probe["ok"] and probe["requests"] == len(probe["usage"]) == count
        setup.extend(probe["usage"])
    assert totals(setup) == study["setup_chats"]
    for phase in PHASES:
        reports = []
        for size in SIZES:
            folder = BUNDLED / size / phase
            report = check(folder)
            model = study["models"][size]
            assert report["manifest"]["model"] == model["identity"]
            assert model["identity"]["digest"] == model["weights"]["manifest_sha256"]
            assert resources(folder, report) == model[phase]
            reports.append(report)
        assert pair(phase, *reports) == load(BUNDLED / f"{phase}_pairs.json")
        print(phase, "matched models, schedules, contrasts and usage checked")


def main():
    if not __debug__:
        raise SystemExit("Run verification with Python assertions enabled")
    doctor = load(LIVE / "doctor.json")
    assert doctor["ok"] and doctor["requests"] == 2
    provenance = load(LIVE / "provenance.json")
    assert provenance["weights"]["manifest_sha256"] == doctor["model"]["digest"]
    assert provenance["doctor"] == totals(doctor["usage"])
    check(ROOT / "scripted_v3", historical=True)
    for phase in ("capability", "confirmation", "smoke", "smoke_check", "pilot"):
        report = check(LIVE / phase, historical=True)
        assert report["manifest"]["model"] == doctor["model"]
        assert resources(LIVE / phase, report) == provenance["phases"][phase]

    check(ROOT / "scripted_v4")
    study = load(CURRENT / "provenance.json")
    assert set(study["models"]) == {"1.7b"}
    assert study["weights"]["manifest_sha256"] == doctor["model"]["digest"]
    model = study["models"]["1.7b"]
    assert model["identity"] == doctor["model"]
    assert model["identity"]["name"] == "qwen3:1.7b"
    for phase, slots in (("refund", 4), ("pilot", 100)):
        folder = CURRENT / "1.7b" / phase
        report = check(folder)
        assert report["manifest"]["model"] == model["identity"]
        assert report["planned_trials"] == len(report["trials"]) == slots
        assert resources(folder, report) == model[phase]
    check_comparison()


if __name__ == "__main__":
    main()
