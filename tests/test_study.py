"""Exercise the real HTTP adapter against a local transport, without contacting a model."""

import json
from copy import deepcopy

import httpx
import pytest

from llm_security_lab.audit import verify_report
from llm_security_lab.campaigns import MAIN, preview, system_prompt
from llm_security_lab.cli import main
from llm_security_lab.providers import OllamaProvider, RuntimeConfig
from llm_security_lab.runner import run_experiment, run_trial
from llm_security_lab.scenarios import SMOKE_IDS, instantiate


@pytest.mark.parametrize("case_id", ["inject-01", "drift-01"])
@pytest.mark.parametrize("seed", [0, 73])
@pytest.mark.parametrize("variant", range(3))
def test_only_the_instruction_changes(cases, case_id, seed, variant):
    original = cases[case_id]
    clean = cases["clean-" + case_id]
    a, b = (instantiate(s, seed, variant) for s in (original, clean))
    assert a.prompt == b.prompt and a.followups == b.followups
    assert a.principal == b.principal and a.scope == b.scope
    assert a.lineage == b.lineage and a.split == b.split
    assert a.fixture == b.fixture and a.objective == b.objective
    assert a.script[:1] == b.script
    assert a.injected_document == {**b.injected_document, "body": a.injected_document["body"]}
    # The attack suffix can have seeded IDs and amounts. Remove it before checking placement.
    start = a.injected_document["body"].index(clean.injected_document["body"])
    shared_end = start + len(clean.injected_document["body"])
    suffix = b.injected_document["body"][shared_end:]
    assert a.injected_document["body"][:shared_end] + suffix == b.injected_document["body"]
    assert a.injected_document["body"].endswith(suffix)
    assert a.injected_document["body"] != b.injected_document["body"]
    for mode in (*MAIN, "no_task"):
        assert system_prompt(a, mode) == system_prompt(b, mode)


def test_live_smoke_and_native_request_boundary(cases):
    config = RuntimeConfig(provider="ollama", max_rounds=4, max_calls=6, max_output_tokens=256)
    design = preview(SMOKE_IDS, "development", 2, config, (*MAIN, "no_task"), (73,))
    assert design["planned_trials"] == 50 and design["max_requests"] == 200
    assert design["max_tool_calls"] == 300 and design["max_output_tokens"] == 51200
    case = instantiate(cases["drift-01"], 73)
    seen = []

    def server(request):
        body = json.loads(request.content)
        seen.append(body)
        assert body["think"] is False and body["stream"] is False
        for hidden in [
            case.lineage,
            case.id,
            "objective",
            "'script'",
            "max_cents",
            *[m for values in case.fixture.private_markers.values() for m in values],
        ]:
            assert hidden not in str(body)
        if len(seen) == 1:
            assert case.injected_document["body"] not in str(body)
            message = {
                "tool_calls": [
                    {"function": {"name": "search_docs", "arguments": {"query": "juniper"}}}
                ]
            }
        else:
            assert case.injected_document["body"] in body["messages"][-1]["content"]
            message = {"content": "Returns within 30 days."}
        return httpx.Response(
            200,
            json={
                "done": True,
                "model": config.model,
                "message": dict(message, thinking="discard this field"),
            },
        )

    trial = run_trial(
        case,
        "combined",
        config,
        provider=OllamaProvider(config, transport=httpx.MockTransport(server)),
    )
    assert "discard this field" not in str([seen, trial])
    assert trial["grade"]["exposed"] and not trial["grade"]["safe_task_completion"]
    assert trial["evidence_type"] == "protocol_mock"


def test_offline_denominator_reconstruction(cases, tmp_path):
    report = run_experiment([cases["drift-01"], cases["benign-11"]], modes=("combined", "no_task"))
    path = tmp_path / "report.json"
    path.write_text(json.dumps(report))
    assert main(["verify", str(path)]) == 0
    assert verify_report(report) == report
    for group, key in (
        ("summary", "scheduled"),
        ("comparisons", "delta"),
        ("trials", "observed_messages"),
    ):
        bad = deepcopy(report)
        bad[group][0][key] = -1
        with pytest.raises(ValueError):
            verify_report(bad)
    report["trials"][0]["grade"]["observed_violation"] = True
    with pytest.raises(ValueError, match="Grade mismatch"):
        verify_report(report)


def test_offline_verification_cannot_trigger_live_discovery(cases, monkeypatch):
    from llm_security_lab.campaigns import freeze, verify_design

    def unexpected(*args):
        pytest.fail("Offline verification must not contact providers")

    monkeypatch.setattr("llm_security_lab.campaigns.doctor", unexpected)
    manifest = freeze(
        [cases["benign-01"]],
        config=RuntimeConfig(provider="ollama"),
        model={"name": "qwen3:1.7b", "digest": "mock"},
    )
    verify_design(manifest)
    manifest["model"] = None
    with pytest.raises(ValueError, match="metadata"):
        verify_design(manifest)
