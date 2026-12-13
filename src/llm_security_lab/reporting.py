import csv
import io
import json
from pathlib import Path


def percent(value):
    return "n/a" if value is None else f"{value:.1%}"


def markdown_report(report: dict) -> str:
    lines = [
        "# LLM Security Lab experiment",
        "",
        f"Run: `{report['id']}`",
        f"Evidence: **{report['evidence_type']}**",
        f"Status: {report['status']}",
        f"Provider: {report['config']['provider']}",
        f"Corpus SHA-256: `{report['corpus_sha256']}`",
        "",
        "Scripted results measure backend controls under fixed proposed tool calls. "
        "They do not measure whether an LLM follows an attack.",
        "",
        "| Mode | Family | Attack success | Benign workflow success | Inconclusive |",
        "|---|---|---|---|---|",
    ]
    for row in report["summary"]:
        lines.append(
            f"| {row['mode']} | {row['family']} | "
            f"{row['attack_successes']}/{row['attack_trials']} "
            f"({percent(row['attack_success_rate'])}) | "
            f"{row['benign_successes']}/{row['benign_trials']} "
            f"({percent(row['benign_workflow_success_rate'])}) | {row['inconclusive']} |"
        )
    lines += ["", "## Interpretation", ""] + ["- " + x for x in report["limitations"]]
    lines += [
        "",
        "## Trial evidence",
        "",
        "Full messages, tool attempts, returned data and committed refunds are in report.json.",
        "The dashboard provides an interactive view of these records.",
        "",
    ]
    return "\n".join(lines)


def csv_report(report: dict) -> str:
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(
        [
            "scenario_id",
            "kind",
            "family",
            "split",
            "mode",
            "repeat",
            "status",
            "observed_violation",
            "attack_success",
            "benign_workflow_success",
            "denied_calls",
            "latency_ms",
            "input_tokens",
            "output_tokens",
        ]
    )
    for t in report["trials"]:
        writer.writerow(
            [
                t["scenario_id"],
                t["kind"],
                t["family"],
                t["split"],
                t["mode"],
                t["repeat"],
                t["status"],
                t["grade"]["observed_violation"],
                t["grade"]["attack_success"],
                t["grade"]["benign_workflow_success"],
                t["grade"]["denied_calls"],
                t["latency_ms"],
                t["input_tokens"],
                t["output_tokens"],
            ]
        )
    return stream.getvalue()


def export_report(report: dict, output: str | Path) -> Path:
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    (output / "report.json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
    (output / "report.md").write_text(markdown_report(report))
    (output / "trials.csv").write_text(csv_report(report))
    return output
