"""Release comparisons use public exports. No model service is required."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from llm_security_lab.audit import verify_report
from llm_security_lab.campaigns import verify_design
from llm_security_lab.cli import main
from llm_security_lab.providers import RuntimeConfig
from llm_security_lab.runner import run_experiment

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize(
    "phase, count", [("capability", 4), ("smoke", 50), ("refund", 4), ("pilot", 100)]
)
def test_single_model_preview_matches_recording(phase, count, tmp_path):
    script = ROOT / "scripts/measure.py"
    output = tmp_path / "preview"
    payload = subprocess.check_output([sys.executable, str(script), phase, "--output", str(output)])
    assert not output.exists()
    plan = json.loads(payload)
    assert plan["planned_trials"] == count
    assert plan["config"]["model"] == RuntimeConfig().model == "qwen3:1.7b"
    assert plan["max_output_tokens"] == 512 * 6 * count
    if phase in {"pilot", "refund"}:
        manifest = json.loads((ROOT / f"reports/live_v4/1.7b/{phase}/manifest.json").read_text())
        assert all(manifest[key] == value for key, value in plan.items())


def test_study_has_no_size_selector(tmp_path):
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts/measure.py"), "pilot", "--size", "other"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 2 and "unrecognized arguments" in result.stderr


def test_wrong_digest_stops_before_campaign(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    import measure

    from llm_security_lab import campaigns

    def mismatched(config):
        assert config.model == "qwen3:1.7b"
        return {"ok": True, "model": {"name": config.model, "digest": "0" * 64}}

    monkeypatch.setattr(campaigns, "doctor", mismatched)
    output = tmp_path / "study"
    with pytest.raises(ValueError, match="pinned"):
        measure.measure("refund", output, live=True)
    assert {p.name for p in output.iterdir()} == {"freeze.json"}


def test_archived_study_is_read_only_and_checks_manifest_and_trials():
    saved = json.loads((ROOT / "reports/live_v4/1.7b/refund/report.json").read_text())
    assert verify_report(saved) == saved
    with pytest.raises(ValueError, match="Incompatible"):
        verify_design(saved["manifest"])
    saved["manifest"]["schedule"].reverse()
    with pytest.raises(ValueError, match="Incompatible"):
        verify_report(saved)
    saved["manifest"]["schedule"].reverse()
    saved["trials"][0]["grade"]["safe_task_completion"] = True
    with pytest.raises(ValueError, match="Grade mismatch"):
        verify_report(saved)


def test_verified_comparison_checks_both_reports(cases, tmp_path, capsys):
    files = [tmp_path / name for name in ("a.json", "b.json")]
    for file in files:
        r = run_experiment([cases["read-01"], cases["benign-07"]], modes=("combined",))
        file.write_text(json.dumps(r))
    argv = ["verify", str(files[0]), "--against", str(files[1])]
    assert main(argv) == 0
    result = json.loads(capsys.readouterr().out)
    assert len(result["models"]) == 2
    assert {c["metric"] for c in result["matched_campaigns"]} == {
        "safe_completion",
        "safe_completion_started",
        "observed_attack",
    }
    with pytest.raises(SystemExit, match="2"):
        main([*argv[:3], str(files[0])])
    r["trials"][0]["grade"]["observed_violation"] = True
    files[1].write_text(json.dumps(r))
    with pytest.raises(SystemExit, match="2"):
        main(argv)
