"""Build the source distribution zip with an explicit file allowlist."""

from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "LLM_Security_Lab_v0.4.2.zip"
FILES = (
    "README.md",
    "IMPROVEMENT_REPORT.md",
    "IMPROVEMENT_REPORT_v3.md",
    "IMPROVEMENT_REPORT_v041.md",
    "LICENSE",
    "pyproject.toml",
    "requirements-tested.txt",
    "MANIFEST.in",
    ".github/workflows/ci.yml",
    ".gitignore",
    ".gitattributes",
    ".dockerignore",
    "Dockerfile",
    "compose.yaml",
    "src/llm_security_lab/*.py",
    "src/llm_security_lab/static/*.js",
    "src/llm_security_lab/static/*.html",
    "src/llm_security_lab/static/*.css",
    "src/llm_security_lab/data/scenarios.json",
    "scripts/*.py",
    "scripts/browser_check.mjs",
    "tests/*.py",
    "tests/*.mjs",
    "docs/*.md",
    "notebooks/*.ipynb",
    "reports/VALIDATION.md",
    "reports/VALIDATION_v2.md",
    "reports/VALIDATION_v3.md",
    "reports/VALIDATION_v041.md",
    "reports/live_v042/DESIGN.md",
    "reports/live_v042/provenance.json",
    "reports/live_v042/refund_pairs.json",
    "reports/live_v042/pilot_pairs.json",
    "reports/live_v042/setup/failed_probe.json",
    "reports/live_v042/setup/loaded_mismatch.json",
    "reports/live_v3/restore.patch",
    "reports/live_v4/DESIGN.md",
    "reports/live_v4/provenance.json",
    "reports/live_v3/DESIGN.md",
    "reports/live_v3/doctor.json",
    "reports/live_v3/capability/restore.patch",
    "reports/live_v3/smoke/restore.patch",
    "reports/live_v3/provenance.json",
)


def main():
    paths = set()
    for pattern in FILES:
        matches = list(ROOT.glob(pattern))
        if not matches:
            raise FileNotFoundError(pattern)
        paths.update(matches)
    for version in ("sample_scripted", "scripted_v2", "scripted_v3", "scripted_v4"):
        for file in ("report.json", "report.md", "trials.csv"):
            paths.add(ROOT / "reports" / version / file)
    archived = ("capability", "confirmation", "smoke", "smoke_check", "pilot")
    live = [ROOT / "reports/live_v3" / phase for phase in archived]
    live.extend(ROOT / "reports/live_v4/1.7b" / phase for phase in ("refund", "pilot"))
    live.extend(
        ROOT / "reports/live_v042" / size / phase
        for size in ("1.7b", "4b")
        for phase in ("refund", "pilot")
    )
    for folder in live:
        for file in (
            "report.json",
            "report.md",
            "trials.csv",
            "freeze.json",
            "execute.json",
            "manifest.json",
        ):
            paths.add(folder / file)
    with ZipFile(TARGET, "w", ZIP_DEFLATED, compresslevel=9) as archive:
        for path in sorted(paths):
            if path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(ROOT):
                raise ValueError(f"Unexpected release file {path}")
            archive.write(path, Path("llm-security-lab") / path.relative_to(ROOT))
    with ZipFile(TARGET) as archive:
        if archive.testzip() is not None or len(archive.namelist()) != len(paths):
            raise ValueError("Archive integrity check failed")
    print(f"Verified {len(paths)} files in {TARGET}")


if __name__ == "__main__":
    main()
