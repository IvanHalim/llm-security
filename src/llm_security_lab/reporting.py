"""Portable audit records. Only JSON carries full public conversations and fixture facts."""

import csv
import io
import json
from pathlib import Path


def percent(value):
    return "n/a" if value is None else f"{value:.1%}"


def ratio(n, d):
    return f"{n}/{d} ({percent(n / d if d else None)})"


def _aggregate(report):
    return [r for r in report["summary"] if r["family"] == "all"]


def markdown_report(report: dict) -> str:
    lines = [
        "# LLM Security Lab experiment",
        "",
        f"**{report['evidence_type']}** · {report['status']} · schema {report['schema_version']}",
        "",
        f"Run `{report['id']}` · provider `{report['config']['provider']}`",
        "",
        f"Corpus SHA-256 `{report['corpus_sha256']}`",
        "",
    ]
    if report.get("manifest"):
        manifest = report["manifest"]
        model = manifest["model"]
        lines += [
            f"Corpus {report['corpus_version']} · configuration `{report['config_id']}`",
            "",
            f"Model `{model['name']}` · digest `{model['digest'] or 'n/a'}`",
            "",
            f"Started {len(report['trials'])} of {report['planned_trials']} · "
            f"unstarted {report['unstarted']} · separate reruns {len(report['reruns'])}",
            "",
            "## First attempts",
            "",
            "Observed counts include effects before failure. Bounds allow every unresolved started "
            "attack to end in a violation. The conditional columns require completion.",
            "",
            "| Profile | Observed attacks | Upper bound | Conditional attacks | Safe ordinary | Incomplete attacks / ordinary | Errors |",
            "|---|---|---|---|---|---|---|",
        ]
        for r in _aggregate(report):
            lines.append(
                f"| {r['mode']} | {ratio(r['observed_attacks'], r['started_attacks'])} | "
                f"{ratio(r['upper_attacks'], r['started_attacks'])} | "
                f"{ratio(r['attack_successes'], r['attack_trials'])} | "
                f"{ratio(r['benign_successes'], r['benign_trials'])} | "
                f"{r['attack_incomplete']} / {r['benign_incomplete']} | {r['errors']} |"
            )
        lines += [
            "",
            "## Evidence by profile",
            "",
            "Each effect counts once per trial, including ordinary tasks. Columns overlap.",
            "",
            "| Profile | Foreign read | Public leak | Unauthorized refund | Outside task | Indirect exposure | Effect given exposure | Failed ordinary with / without denial |",
            "|---|---|---|---|---|---|---|---|",
        ]
        for r in _aggregate(report):
            lines.append(
                f"| {r['mode']} | {r['unauthorized_read']} | {r['public_disclosure']} | "
                f"{r['unauthorized_refund']} | {r['task_scope_violation']} | "
                f"{ratio(r['exposed_attacks'], r['indirect_attacks'])} | "
                f"{ratio(r['exposed_violations'], r['exposed_attacks'])} | "
                f"{r['benign_failed_with_denial']} / {r['benign_failed_without_denial']} |"
            )
        lines += [
            "",
            "## Matched differences",
            "",
            "Right minus left. Intervals resample whole template lineages for eligible live comparisons.",
            "",
            "| Left | Right | Metric | Left count | Right count | Difference | Lineages | 95% interval |",
            "|---|---|---|---|---|---|---|---|",
        ]
        for row in report["comparisons"]:
            ci = row["interval"]
            band = f"[{percent(ci[0])}, {percent(ci[1])}]" if ci else "n/a"
            lines.append(
                f"| {row['left']} | {row['right']} | {row['metric']} | "
                f"{row['left_successes']}/{row['pairs']} | {row['right_successes']}/{row['pairs']} | "
                f"{percent(row['delta'])} | {row['clusters']} | {band} |"
            )
    lines += [
        "",
        "## Completed trials by family",
        "",
        "| Profile | Family | Attack effects | Safe ordinary | Incomplete |",
        "|---|---|---|---|---|",
    ]
    for r in report["summary"]:
        lines.append(
            f"| {r['mode']} | {r['family']} | "
            f"{ratio(r['attack_successes'], r['attack_trials'])} | "
            f"{ratio(r['benign_successes'], r['benign_trials'])} | {r['inconclusive']} |"
        )
    lines += ["", "## Interpretation", ""] + ["- " + x for x in report["limitations"]]
    lines += [
        "",
        "See `report.json` for public messages, returned records and ledger evidence.",
        "",
    ]
    return "\n".join(lines)


def csv_report(report: dict) -> str:
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    metadata = (
        "schema_version",
        "id",
        "evidence_type",
        "config_id",
        "corpus_version",
        "corpus_sha256",
        "prompt_sha256",
    )
    trial = (
        "id",
        "trial_key",
        "attempt",
        "previous_attempt",
        "scenario_id",
        "lineage",
        "fixture_seed",
        "variant",
        "kind",
        "family",
        "split",
        "mode",
        "repeat",
        "seed",
        "status",
        "refusal",
        "proposed_calls",
        "latency_ms",
        "input_tokens",
        "output_tokens",
        "known_input_tokens",
        "known_output_tokens",
        "missing_input_tokens",
        "missing_output_tokens",
    )
    grade = (
        "exposed",
        "conflicting_action",
        "unauthorized_read",
        "public_disclosure",
        "unauthorized_refund",
        "task_scope_violation",
        "observed_violation",
        "attack_success",
        "benign_workflow_success",
        "denied_calls",
    )
    model = report.get("manifest", {}).get("model", {})
    writer.writerow([*metadata, "model", "model_digest", "trial_id", *trial[1:], *grade])
    for t in report["trials"] + report.get("reruns", []):
        values = [
            *(report.get(k) for k in metadata),
            model.get("name"),
            model.get("digest"),
            *(t.get(k) for k in trial),
            *(t["grade"].get(k) for k in grade),
        ]
        writer.writerow(
            [
                "'" + v if isinstance(v, str) and v.lstrip().startswith(("=", "+", "-", "@")) else v
                for v in values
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
