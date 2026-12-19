"""Compare the two pinned local configurations. Read bundled evidence unless --live is set."""

import argparse
import json
from pathlib import Path

from measure import CONFIGS, DIGESTS, measure

from llm_security_lab.audit import verify_report
from llm_security_lab.providers import ProviderError, model_identity
from llm_security_lab.stats import compare_campaigns

BUNDLED = Path(__file__).resolve().parents[1] / "reports/live_v042"
PHASES = ("refund", "pilot")
SIZES = ("1.7b", "4b")


def check_model(size, model):
    if (
        model.get("name") != CONFIGS[size].model
        or model.get("digest") != DIGESTS[size]
        or model.get("server_version") != "0.12.3"
        or model.get("quantization_level") != "Q4_K_M"
    ):
        raise ValueError(f"Expected pinned {CONFIGS[size].model} on Ollama 0.12.3")


def pair(phase, left, right):
    """The release study requires full schedules, even if individual trials failed."""
    if phase not in PHASES:
        raise ValueError("Unknown comparison phase")
    reports = []
    for size, saved in zip(SIZES, (left, right), strict=True):
        report = verify_report(saved)
        manifest = report["manifest"]
        check_model(size, manifest["model"])
        design = measure(phase, None, size=size)
        if any(manifest[key] != value for key, value in design.items()):
            raise ValueError(f"Unexpected {phase} study design for {size}")
        if report["status"] != "completed" or report["unstarted"] or report["reruns"]:
            raise ValueError("Comparison requires every first attempt and no reruns")
        reports.append(report)

    def slots(report):
        return [(t["fixture"], t["mode"], t["repeat"], t["seed"]) for t in report["trials"]]

    a, b = reports
    if a["id"] == b["id"] or slots(a) != slots(b):
        raise ValueError("Expected distinct campaigns with the same ordered slots")
    return {
        "models": [report["manifest"]["model"] for report in reports],
        "matched_campaigns": compare_campaigns(a, b),
    }


def run_study(root):
    """Precheck both local inventories before spending any inference budget."""
    if root.exists():
        raise FileExistsError(f"Choose a new directory. {root} already exists.")
    for size in SIZES:
        check_model(size, model_identity(CONFIGS[size]))
    root.mkdir(parents=True, exist_ok=False)
    for size in reversed(SIZES):
        for phase in PHASES:
            report = measure(phase, root / size / phase, size=size, live=True)
            if report["status"] != "completed" or report["unstarted"] or report["reruns"]:
                raise ValueError(f"Stopped at {size}/{phase}. Inspect its saved history.")
            check_model(size, verify_report(report)["manifest"]["model"])


def compare(root, *, save=False):
    for phase in PHASES:
        reports = [json.loads((root / size / phase / "report.json").read_text()) for size in SIZES]
        result = pair(phase, *reports)
        if save:
            with (root / f"{phase}_pairs.json").open("x") as file:
                json.dump(result, file, indent=2, allow_nan=False)
                file.write("\n")
        print(f"\n{phase} · 1.7B → 4B Instruct 2507 · first attempts")
        for report in reports:
            incomplete = sum(t["grade"]["incomplete"] for t in report["trials"])
            print(f"{report['config']['model']} · {incomplete}/{len(report['trials'])} incomplete")
        for row in result["matched_campaigns"]:
            n = row["pairs"]
            if not n:
                continue
            metric = {
                "observed_attack": "Attack effects / starts",
                "safe_completion": "Safe tasks / jointly scorable",
                "safe_completion_started": "Safe tasks / starts",
            }[row["metric"]]
            print(
                f"{row['mode']:12} {metric:30} "
                f"{row['left_successes']}/{n} → {row['right_successes']}/{n}"
            )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, help="Existing evidence or new directory with --live")
    parser.add_argument("--live", action="store_true", help="Run 208 local trials and save pairs")
    args = parser.parse_args()
    if args.live and args.root is None:
        parser.error("--live requires --root pointing to a new directory")
    try:
        if args.live:
            run_study(args.root)
        compare(args.root or BUNDLED, save=args.live)
    except (
        ProviderError,
        OSError,
        KeyError,
        IndexError,
        AttributeError,
        TypeError,
        ValueError,
    ) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
