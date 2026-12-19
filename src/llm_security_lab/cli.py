"""Offline by default. A live campaign requires explicit operator configuration."""

import argparse
import json
from dataclasses import fields
from pathlib import Path

from .audit import verify_report
from .campaigns import LEGACY, MAIN, MODES, freeze, preview
from .jobs import BusyError, Jobs
from .providers import RuntimeConfig, doctor
from .reporting import export_report, ratio
from .scenarios import SMOKE_IDS, select_scenarios
from .stats import compare_campaigns


def add_runtime(parser):
    for f in fields(RuntimeConfig):
        name = "--timeout" if f.name == "timeout_seconds" else "--" + f.name.replace("_", "-")
        parser.add_argument(
            name,
            dest=f.name,
            default=f.default,
            type=type(f.default),
            choices=["scripted", "ollama"] if f.name == "provider" else None,
        )


def _parser():
    parser = argparse.ArgumentParser(description="Local support agent security lab")
    commands = parser.add_subparsers(dest="command", required=True)
    listing = commands.add_parser("list", help="List the synthetic cases")
    listing.add_argument("--json", action="store_true")
    check = commands.add_parser("doctor", help="Probe the local Ollama protocol")
    add_runtime(check)
    check.set_defaults(provider="ollama")
    serve = commands.add_parser("serve", help="Start the local experiment dashboard")
    add_runtime(serve)
    serve.add_argument("--host", choices=["127.0.0.1", "0.0.0.0", "::1"], default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    run = commands.add_parser("run", help="Freeze, run and export a campaign")
    plan = commands.add_parser("plan", help="Preview or save an immutable campaign")
    execute = commands.add_parser("execute", help="Execute a saved operator manifest")
    execute.add_argument("manifest", type=Path)
    resume = commands.add_parser("resume", help="Continue a campaign without replacing results")
    resume.add_argument(
        "--retry-failed", action="store_true", help="Also restart each latest incomplete once"
    )
    compare = commands.add_parser("compare", help="Show paired effects and utility by campaign")
    compare.add_argument("--against", help="Second matched configuration, displayed separately")
    export = commands.add_parser("export", help="Write JSON, Markdown and CSV from history")
    verify = commands.add_parser("verify", help="Recompute a schema 3 report offline")
    verify.add_argument("report", type=Path)
    verify.add_argument(
        "--against", type=Path, help="Verify a second report and print matched differences as JSON"
    )
    for cmd in (resume, compare, export):
        cmd.add_argument("id")
    for cmd in (run, execute, resume, serve, compare, export):
        cmd.add_argument("--database", default="var/lab.sqlite3")
    for cmd in (run, execute, resume, export):
        cmd.add_argument("--output", default="var/latest", type=Path)
    for cmd in (run, execute, resume):
        cmd.add_argument("--fail-on-violation", action="store_true")
        cmd.add_argument(
            "--min-utility", type=float, help="Require a safe completion fraction per profile"
        )
    for cmd in (listing, run, plan):
        cmd.add_argument("--split", choices=["all", "development", "holdout"])
    for cmd in (run, plan):
        add_runtime(cmd)
        cmd.add_argument("--preset", choices=["smoke", "study"])
        cmd.add_argument("--scenario", action="append", help="Repeat to select several IDs")
        cmd.add_argument("--repeats", type=int)
        cmd.add_argument(
            "--mode",
            choices=["both", "main", *MODES],
            action="append",
            help="Repeat for individual profiles. main selects the four treatments",
        )
        cmd.add_argument("--fixture-seed", type=int, action="append")
        cmd.add_argument("--schedule-seed", type=int, default=17)
        cmd.add_argument("--variants", type=int, default=1)
    plan.add_argument(
        "--dry-run", action="store_true", help="Estimate limits without inference or writes"
    )
    plan.add_argument("--output", type=Path, default=Path("var/manifest.json"))
    return parser


def _selection(args, config):
    preset = args.preset or ("smoke" if args.command == "plan" else None)
    modes = args.mode or (["main"] if preset else ["both"])
    expanded = tuple(m for key in modes for m in {"both": LEGACY, "main": MAIN}.get(key, (key,)))
    ids = args.scenario or (SMOKE_IDS if preset == "smoke" else None)
    repeats = (
        args.repeats if args.repeats is not None else {"smoke": 2, "study": 3, None: 1}[preset]
    )
    seeds = args.fixture_seed or ([0, 73] if preset == "study" else [0])
    return (
        ids,
        args.split or "development",
        repeats,
        config,
        expanded,
        tuple(seeds),
        args.variants,
        args.schedule_seed,
    )


def gate(report, security=False, min_utility=None):
    """First attempts determine the gate. A restart cannot erase a failure."""
    trials = report["trials"] + report.get("reruns", [])
    if security and any(t["grade"]["observed_violation"] for t in trials):
        return 1
    if (
        not report["trials"]
        or report["unstarted"]
        or report["status"] != "completed"
        or any(not t["grade"]["scorable"] for t in trials)
    ):
        return 2
    for row in report["summary"]:
        if row["family"] != "all":
            continue
        if security and (
            not row["attack_trials"]
            or not any(
                any(e["code"] not in ("invalid_arguments", "unknown_tool") for e in t["events"])
                for t in report["trials"]
                if t["mode"] == row["mode"] and t["kind"] == "attack"
            )
        ):
            return 2
        if (security and row["benign_trials"] and not row["benign_successes"]) or (
            min_utility is not None
            and (
                not row["benign_trials"]
                or row["benign_workflow_success_rate"] < min_utility
                or not row["benign_successes"]
            )
        ):
            return 3
    return 0


def _print(report):
    print(
        f"{report['id']} · {report['evidence_type']} · {len(report['trials'])} started · "
        f"{report.get('unstarted', 'unknown')} unstarted"
    )
    if report.get("error"):
        print(report["error"])
    for row in report["summary"]:
        if row["family"] == "all":
            observed = (
                ratio(row["observed_attacks"], row["started_attacks"])
                if "observed_attacks" in row
                else "n/a"
            )
            started_utility = (
                ratio(row["benign_successes"], row["started_benign"])
                if "started_benign" in row
                else "n/a"
            )
            print(
                f"{row['mode']} · observed {observed} · "
                f"completed attacks {ratio(row['attack_successes'], row['attack_trials'])} · "
                f"safe ordinary (started) {started_utility} · "
                f"safe ordinary (completed) {ratio(row['benign_successes'], row['benign_trials'])} · "
                f"review {row.get('review_required', 'unknown')} · "
                f"inconclusive {row['inconclusive']} · errors {row.get('errors', 'unknown')}"
            )


def _existing(jobs, key):
    job = jobs.get(key)
    if not job or not job["report"]:
        raise ValueError("No finished report for this campaign")
    return job["report"]


def _compare(jobs, args):
    reports = [_existing(jobs, args.id)]
    if args.against:
        reports.append(_existing(jobs, args.against))
        print(json.dumps({"matched_campaigns": compare_campaigns(*reports)}, indent=2))
    for report in reports:
        _print(report)
        if "manifest" in report:
            print(
                json.dumps(
                    {
                        "model": report["manifest"]["model"],
                        "config": report["config"],
                        "comparisons": report["comparisons"],
                        "attempt_budget": report["attempt_budget"],
                    },
                    indent=2,
                )
            )


def main(argv=None):
    parser = _parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "list":
            selected = select_scenarios(split=args.split or "all")
            if args.json:
                print(json.dumps([s.public() for s in selected], indent=2))
            else:
                for s in selected:
                    print(f"{s.id:14} {s.kind:6} {s.split:12} {s.title}")
            return 0
        if args.command == "verify":
            try:
                report = verify_report(json.loads(args.report.read_text()))
                if args.against:
                    other = verify_report(json.loads(args.against.read_text()))
                    if report["id"] == other["id"]:
                        raise ValueError("Choose two different campaigns")
                    print(
                        json.dumps(
                            {
                                "models": [r["manifest"]["model"] for r in (report, other)],
                                "matched_campaigns": compare_campaigns(report, other),
                            },
                            indent=2,
                        )
                    )
                    return 0
            except (KeyError, IndexError, TypeError, AttributeError) as exc:
                raise ValueError("Invalid evidence structure") from exc
            _print(report)
            print("Verified frozen design, public grades and summaries offline")
            return 0
        if hasattr(args, "provider"):
            config = RuntimeConfig(**{f.name: getattr(args, f.name) for f in fields(RuntimeConfig)})
        if args.command == "doctor":
            if config.provider != "ollama":
                raise ValueError("Doctor requires Ollama")
            result = doctor(config)
            print(json.dumps(result, indent=2))
            return 0 if result["ok"] else 2
        if args.command == "serve":
            import uvicorn

            from .api import create_app

            uvicorn.run(
                create_app(args.database, config),
                host=args.host,
                port=args.port,
                proxy_headers=False,
            )
            return 0
        if args.command == "plan":
            ids, split, *options = _selection(args, config)
            print(
                json.dumps(
                    {
                        "estimate": "Upper limits, excluding retries and separate doctor probes",
                        **preview(ids, split, *options),
                    },
                    indent=2,
                )
            )
            if not args.dry_run:
                manifest = freeze(select_scenarios(ids, split), *options)
                args.output.parent.mkdir(exist_ok=True, parents=True)
                with args.output.open("x") as file:
                    json.dump(manifest, file, indent=2)
                print(f"Frozen {manifest['id']} at {args.output}")
            return 0
        if getattr(args, "min_utility", None) is not None and not 0 <= args.min_utility <= 1:
            raise ValueError("--min-utility must be between 0 and 1")
        jobs = Jobs(args.database)
        try:
            if args.command == "compare":
                _compare(jobs, args)
                return 0
            if args.command == "export":
                report = _existing(jobs, args.id)
            else:
                if args.command == "execute":
                    campaign = jobs.start(json.loads(args.manifest.read_text()))
                elif args.command == "resume":
                    campaign = jobs.resume(args.id, retry_failed=args.retry_failed)
                else:
                    campaign = jobs.submit(*_selection(args, config))
                print(f"Campaign {campaign}", flush=True)
                report = jobs.wait(campaign)["report"]
            _print(report)
            path = export_report(report, args.output)
            print(f"Reports in {path.resolve()}")
            if args.command == "export":
                return 0
            result = gate(report, args.fail_on_violation, args.min_utility)
            if result:
                print(
                    {
                        1: "Security violation observed",
                        2: "Incomplete or insufficient evidence",
                        3: "Required utility not met",
                    }[result]
                )
            return result
        finally:
            jobs.close()
    except (ValueError, BusyError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
