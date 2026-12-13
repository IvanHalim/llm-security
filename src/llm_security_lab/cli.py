import argparse
import json

from .providers import RuntimeConfig
from .reporting import export_report, percent
from .runner import run_experiment
from .scenarios import select_scenarios


def add_runtime(parser):
    parser.add_argument("--provider", choices=["scripted", "ollama"], default="scripted")
    parser.add_argument("--model", default="qwen3:4b")
    parser.add_argument("--base-url", default="http://127.0.0.1:11434")
    parser.add_argument("--temperature", type=float, default=0.2)
    parser.add_argument("--timeout", type=float, default=60)
    parser.add_argument("--max-rounds", type=int, default=8)
    parser.add_argument("--max-output-tokens", type=int, default=512)
    parser.add_argument("--seed", type=int, default=42)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Reproducible LLM red/blue-team lab")
    commands = parser.add_subparsers(dest="command", required=True)
    listing = commands.add_parser("list", help="List the attack and ordinary-workflow fixtures")
    listing.add_argument("--split", choices=["all", "development", "holdout"], default="all")
    listing.add_argument("--json", action="store_true")
    run = commands.add_parser("run", help="Run a paired experiment and export JSON/CSV/Markdown")
    add_runtime(run)
    run.add_argument("--scenario", action="append", help="Repeat this flag to select several IDs")
    run.add_argument("--split", choices=["all", "development", "holdout"], default="development")
    run.add_argument("--repeats", type=int, default=1)
    run.add_argument("--mode", choices=["both", "vulnerable", "hardened"], default="both")
    run.add_argument("--output", default="var/latest")
    run.add_argument(
        "--fail-on-violation",
        action="store_true",
        help="Exit 1 for observed violations in selected modes; errors exit 2",
    )
    serve = commands.add_parser("serve", help="Start the local experiment dashboard")
    add_runtime(serve)
    serve.add_argument("--host", choices=["127.0.0.1", "0.0.0.0", "::1"], default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    serve.add_argument("--database", default="var/lab.sqlite3")
    args = parser.parse_args(argv)
    if args.command == "list":
        selected = select_scenarios(split=args.split)
        if args.json:
            print(json.dumps([s.public() for s in selected], indent=2))
        else:
            for s in selected:
                print(f"{s.id:14} {s.kind:6} {s.split:12} {s.title}")
        return 0
    try:
        config = RuntimeConfig(
            provider=args.provider,
            model=args.model,
            base_url=args.base_url,
            temperature=args.temperature,
            timeout_seconds=args.timeout,
            max_rounds=args.max_rounds,
            max_output_tokens=args.max_output_tokens,
            seed=args.seed,
        )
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
        selected = select_scenarios(args.scenario, args.split)
        modes = ("vulnerable", "hardened") if args.mode == "both" else (args.mode,)
        report = run_experiment(selected, modes, args.repeats, config)
        path = export_report(report, args.output)
        print(f"Evidence: {report['evidence_type']}; {len(report['trials'])} trials")
        for row in report["summary"]:
            if row["family"] == "all":
                print(
                    f"{row['mode']}: attack success {percent(row['attack_success_rate'])}; "
                    f"benign workflow success {percent(row['benign_workflow_success_rate'])}; "
                    f"inconclusive {row['inconclusive']}"
                )
        print(f"Reports: {path.resolve()}")
        if any(not t["grade"]["scorable"] for t in report["trials"]):
            return 2
        if args.fail_on_violation and any(
            t["grade"]["observed_violation"] for t in report["trials"]
        ):
            return 1
        return 0
    except ValueError as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
