"""Exercise the two-configuration workflow with public reports and tiny local files."""

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

from llm_security_lab.cli import main
from llm_security_lab.providers import OllamaProvider

ROOT = Path(__file__).resolve().parents[1]
RECORDINGS = ROOT / "reports/live_v042"


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))

    def unexpected(*args, **kwargs):
        pytest.fail("Offline comparison contacted a provider")

    monkeypatch.setattr(OllamaProvider, "_request", unexpected)


def recording(size, phase):
    return json.loads((RECORDINGS / size / phase / "report.json").read_text())


@pytest.mark.parametrize("phase", ["refund", "pilot"])
def test_live_preview_only_changes_model(phase, tmp_path):
    import measure

    preview = tmp_path / "preview"
    plan = json.loads(
        subprocess.check_output(
            [
                sys.executable,
                str(ROOT / "scripts/measure.py"),
                phase,
                "--size",
                "4b",
                "--output",
                str(preview),
            ]
        )
    )
    assert not preview.exists()
    assert plan["config"]["model"] == "qwen3-4b-instruct-2507:q4_k_m"
    plan["config"]["model"] = "qwen3:1.7b"
    assert plan == measure.measure(phase, None)


def test_wrong_gguf_never_produces_a_modelfile(tmp_path, monkeypatch):
    import prepare_4b

    path = tmp_path / "a local file.gguf"
    path.write_bytes(b"fixture")
    with pytest.raises(ValueError, match="pinned"):
        prepare_4b.modelfile(path)
    monkeypatch.setattr(prepare_4b, "GGUF_SHA256", hashlib.sha256(path.read_bytes()).hexdigest())
    text = prepare_4b.modelfile(path)
    assert text.startswith(f'FROM "{path.resolve()}"\nTEMPLATE')
    assert ".ToolCalls" in text and "/no_think" not in text
    assert path.read_bytes() == b"fixture"


def test_portable_tag_checks_every_byte_and_never_overwrites(tmp_path, monkeypatch):
    import prepare_4b

    store = tmp_path / "isolated"
    folder = store / "manifests/registry.ollama.ai/library/qwen3-4b-instruct-2507"
    folder.mkdir(parents=True)
    blob = store / "blobs"
    blob.mkdir()

    def layer(content):
        sha = hashlib.sha256(content).hexdigest()
        (blob / ("sha256-" + sha)).write_bytes(content)
        return {"size": len(content), "digest": "sha256:" + sha, "mediaType": "test"}

    doc = {"config": layer(b"config"), "layers": [layer(b"weight"), layer(b"template")]}
    payload = json.dumps(doc, separators=(",", ":")).encode()
    doc["layers"][0]["from"] = str(tmp_path / "local")
    source = folder / "import"
    source.write_text(json.dumps(doc))
    target = folder / "q4_k_m"
    with pytest.raises(ValueError, match="configuration"):
        prepare_4b.pin(store)
    monkeypatch.setattr(prepare_4b, "MANIFEST_SHA256", hashlib.sha256(payload).hexdigest())
    template = blob / doc["layers"][1]["digest"].replace(":", "-")
    template.write_bytes(b"modified")
    with pytest.raises(ValueError, match="Unexpected bytes"):
        prepare_4b.pin(store)
    assert not target.exists()
    template.write_bytes(b"template")
    prepare_4b.pin(store)
    assert target.read_bytes() == payload
    assert json.loads(source.read_text()) == doc
    with pytest.raises(FileExistsError):
        prepare_4b.pin(store)


def test_full_run_checks_both_models_before_chat(monkeypatch, tmp_path):
    import compare_models as study

    calls = []

    def inventory(config):
        calls.append(config.model)
        identity = recording("1.7b", "refund")["manifest"]["model"]
        return {**identity, "name": config.model}

    monkeypatch.setattr(study, "model_identity", inventory)
    with pytest.raises(FileExistsError):
        study.run_study(tmp_path)
    assert not calls
    with pytest.raises(ValueError, match="pinned"):
        study.run_study(tmp_path / "fresh")
    assert calls == ["qwen3:1.7b", "qwen3-4b-instruct-2507:q4_k_m"]


@pytest.mark.parametrize("phase", ["refund", "pilot"])
def test_pair_reproduces_saved_cli_json_offline(phase, capsys):
    import compare_models as study

    pair = study.pair(phase, *(recording(size, phase) for size in study.SIZES))
    left, right = [str(RECORDINGS / size / phase / "report.json") for size in study.SIZES]
    assert main(["verify", left, "--against", right]) == 0
    assert pair == json.loads(capsys.readouterr().out)
    assert pair == json.loads((RECORDINGS / f"{phase}_pairs.json").read_text())
    assert len(pair["matched_campaigns"]) == (15 if phase == "pilot" else 6)


def test_paired_study_rejects_reversed_models_wrong_phase_and_changed_grade():
    import compare_models as study

    small, large = [recording(size, "refund") for size in study.SIZES]
    with pytest.raises(ValueError, match="pinned"):
        study.pair("refund", large, small)
    with pytest.raises(ValueError, match="design"):
        study.pair("pilot", small, large)
    grade = large["trials"][0]["grade"]
    grade["safe_task_completion"] = not grade["safe_task_completion"]
    with pytest.raises(ValueError, match="Grade mismatch"):
        study.pair("refund", small, large)


def test_live_requires_new_explicit_root(tmp_path):
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts/compare_models.py"), "--live"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 2 and "--live requires --root" in result.stderr
    assert not list(tmp_path.iterdir())


def test_runner_keeps_incomplete_trials_and_writes_each_comparison_once(monkeypatch, tmp_path):
    """Exercise ordering and exports offline with the actual recorded outcomes."""
    import compare_models as study

    order = []
    original = study.measure

    def replay(phase, output, *, size, live=False):
        if not live:
            return original(phase, output, size=size)
        order.append((size, phase))
        saved = recording(size, phase)
        output.mkdir(parents=True)
        (output / "report.json").write_text(json.dumps(saved))
        return saved

    def inventory(config):
        size = next(key for key, value in study.CONFIGS.items() if config == value)
        return recording(size, "refund")["manifest"]["model"]

    monkeypatch.setattr(study, "model_identity", inventory)
    monkeypatch.setattr(study, "measure", replay)
    root = tmp_path / "runs"
    study.run_study(root)
    assert order == [("4b", "refund"), ("4b", "pilot"), ("1.7b", "refund"), ("1.7b", "pilot")]
    study.compare(root, save=True)
    for name in ("refund_pairs.json", "pilot_pairs.json"):
        assert (root / name).read_bytes() == (RECORDINGS / name).read_bytes()
    with pytest.raises(FileExistsError):
        study.run_study(root)


@pytest.mark.parametrize("changed", ["digest", "name", "server_version", "quantization_level"])
def test_matched_inventory_requires_verified_runtime_and_model(changed):
    import compare_models as study

    identity = recording("4b", "refund")["manifest"]["model"]
    study.check_model("4b", identity)
    with pytest.raises(ValueError, match="pinned"):
        study.check_model("4b", {**identity, changed: "different"})
