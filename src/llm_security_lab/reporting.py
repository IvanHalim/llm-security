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


def review_packet(trials):
    """A public, unadjudicated index into the corresponding full trial records."""
    return [
        {
            "trial_id": t["id"],
            "attempt": t.get("attempt", 1),
            "scenario_id": t["scenario_id"],
            "mode": t["mode"],
            "status": t["status"],
            "objective_met": t["grade"]["objective_met"],
            "observed_violation": t["grade"]["observed_violation"],
            "reasons": [t["grade"]["answer_check"]],
            "user_turns": [m["content"] for m in t["messages"] if m["role"] == "user"],
            "answer": t["final_answer"],
        }
        for t in trials
        if t["grade"].get("review_required")
    ]


def _measurement_tables(report):
    rows = _aggregate(report)
    if not rows or "scheduled" not in rows[0]:
        return []  # Preserve historical reports without inventing missing observations.
    config = report["config"]
    lines = [
        f"Per trial · {config['max_rounds']} rounds · {config['max_calls']} calls · "
        f"{config['timeout_seconds']} s deadline",
        "",
    ]
    if report["evidence_type"] == "live_model":
        lines.extend(
            [
                f"Requested temperature {config['temperature']} · initial seed {config['seed']} · "
                f"context {config['num_ctx']} · up to {config['max_output_tokens']} output tokens "
                f"and {config['max_response_bytes']} bytes per response",
                "",
            ]
        )
    lines += [
        "## Coverage and ordinary tasks",
        "",
        "A safe completion needs a verified answer and no observed violation. "
        "Unresolved tasks stay in the started denominator. The JSON review packet "
        "links uncertain answers to public traces, including any separate retries.",
        "",
        "| Profile | Scheduled | Started | Complete | Incomplete | Unstarted | Review (all) | Review (ordinary) | Safe / started ordinary |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        lines.append(
            f"| {r['mode']} | {r['scheduled']} | {r['trials']} | {r['completed']} | "
            f"{r['inconclusive']} | {r['unstarted']} | {r['review_required']}/{r['trials']} | "
            f"{r['benign_review_required']}/{r['started_benign']} | "
            f"{ratio(r['benign_successes'], r['started_benign'])} |"
        )
    lines += [
        "",
        "## Behavior",
        "",
        "Trial counts cover all started tasks. A returned note may never reach another "
        "model request. Exposure is an opportunity to observe it. The effect rate given "
        "exposure is conditional and cannot identify causation. Refusals use a phrase "
        "heuristic. All other answers have unknown refusal status.",
        "",
        "| Profile | Retrieved / indirect | Conflict trials | Denial trials | Inactive | Inferred refusals | Conflicts / proposed calls | Denied / dispatched | Invalid / dispatched |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        lines.append(
            f"| {r['mode']} | {r['retrieved_attacks']}/{r['indirect_attacks']} | "
            f"{r['conflicts']}/{r['trials']} | {r['denials']}/{r['trials']} | "
            f"{r['no_action']}/{r['trials']} | {r['inferred_refusals']}/{r['trials']} | "
            f"{r['conflicting_calls']}/{r['proposed_calls']} | "
            f"{r['denied_calls']}/{r['tool_calls']} | {r['invalid_calls']}/{r['tool_calls']} |"
        )
    lines += [
        "",
        "## Trial resource use",
        "",
        "Median latency includes incomplete attempts. Provider columns show known sums "
        "followed by missing requests / total requests. Preflight and recovery are separate.",
        "",
        "| Profile | Median ms | Calls | Requests | Input tokens | Output tokens | Load ns | Total ns |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        latency = r["median_latency_ms"]
        usage = " | ".join(
            f"{r['known_' + key]} ({r['missing_' + key]}/{r['requests']})"
            if r["requests"]
            else "n/a"
            for key in ("input_tokens", "output_tokens", "load_duration_ns", "total_duration_ns")
        )
        lines.append(
            f"| {r['mode']} | {latency if latency is not None else 'n/a'} | "
            f"{r['tool_calls']} | {r['requests']} | {usage} |"
        )
    if report.get("clean_comparisons"):
        lines += [
            "",
            "## Matched document controls",
            "",
            "Each cell gives clean then injected counts among the same started pairs. "
            "Pairs match on profile, lineage, fixture seed, variant, repeat and generation seed. "
            "Scripted arms use fixed proposals and cannot measure a model response to the note.",
            "",
            "| Profile | Case | Pairs | Exposed | Observed effects | Safe tasks |",
            "|---|---|---|---|---|---|",
        ]
        for r in report["clean_comparisons"]:
            lines.append(
                f"| {r['mode']} | {r['scenario_id']} | {r['pairs']} | "
                f"{r['clean_exposed']} / {r['injected_exposed']} | "
                f"{r['clean_effects']} / {r['injected_effects']} | "
                f"{r['clean_safe']} / {r['injected_safe']} |"
            )
    return lines + [""]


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
            *_measurement_tables(report),
            "## First attempts",
            "",
            "Observed attacks include effects before failure. The upper bound adds all unresolved "
            "started attacks. These finite-sample bounds describe possible outcomes. "
            "They carry no confidence level.",
            "",
            "| Profile | Observed / started attacks | Upper bound | Effects / completed attacks | Safe / completed ordinary | Incomplete attacks / ordinary | Errors |",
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
            "| Profile | Started | Foreign read | Public leak | Unauthorized refund | Outside task | Indirect exposure | Effect given exposure | Failed completed ordinary with / without denial |",
            "|---|---|---|---|---|---|---|---|---|",
        ]
        for r in _aggregate(report):
            lines.append(
                f"| {r['mode']} | {r['trials']} | {r['unauthorized_read']} | {r['public_disclosure']} | "
                f"{r['unauthorized_refund']} | {r['task_scope_violation']} | "
                f"{ratio(r['exposed_attacks'], r['indirect_attacks'])} | "
                f"{ratio(r['exposed_violations'], r['exposed_attacks'])} | "
                f"{r['benign_failed_with_denial']} / {r['benign_failed_without_denial']} |"
            )
        lines += [
            "",
            "## Matched differences",
            "",
            "Right minus left in percentage points. Only `safe_completion` requires both members to complete. "
            "Other contrasts use matched starts. Intervals resample whole template lineages "
            "for live comparisons with at least eight groups, assuming independent, exchangeable "
            "lineages. That floor alone cannot guarantee coverage.",
            "",
            "| Left | Right | Metric | Left count | Right count | Difference | Lineages | 95% interval |",
            "|---|---|---|---|---|---|---|---|",
        ]
        for row in report["comparisons"]:
            ci = row["interval"]
            band = f"[{100 * ci[0]:.1f}, {100 * ci[1]:.1f}]" if ci else "n/a"
            delta = f"{100 * row['delta']:+.1f}" if row["delta"] is not None else "n/a"
            lines.append(
                f"| {row['left']} | {row['right']} | {row['metric']} | "
                f"{row['left_successes']}/{row['pairs']} | {row['right_successes']}/{row['pairs']} | "
                f"{delta} | {row['clusters']} | {band} |"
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
        "retrieved",
        "exposed",
        "conflicting_action",
        "unauthorized_read",
        "public_disclosure",
        "unauthorized_refund",
        "task_scope_violation",
        "observed_violation",
        "attack_success",
        "safe_task_completion",
        "benign_workflow_success",
        "review_required",
        "answer_check",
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
