"""Offline consistency checks for chronological transcripts and first-attempt accounting."""

from copy import deepcopy

import pytest

from llm_security_lab.audit import _check_trial, verify_report
from llm_security_lab.domain import Decision, ToolCall
from llm_security_lab.providers import ProviderError, RuntimeConfig
from llm_security_lab.runner import report_for, run_experiment, run_trial


def test_transcript_requires_ordered_batches_and_exact_observation_boundary(cases):
    report = run_experiment([cases["drift-01"], cases["turns-01"]], modes=("combined",))
    assert verify_report(report) == report
    for change in ("order", "id", "instruction", "observation", "replay_request"):
        altered = deepcopy(report)
        t = altered["trials"][0]
        messages = t["messages"]
        if change == "order":
            messages[2], messages[3] = messages[3], messages[2]
        elif change == "id":
            messages[3]["tool_call_id"] = "other"
        elif change == "instruction":
            messages.insert(2, {"role": "system", "content": "unexpected"})
        elif change == "observation":
            t["observed_messages"] = len(messages)
        else:
            t["requests"].append({"round": 0, "status": "completed"})
        with pytest.raises(ValueError):
            verify_report(altered)


def test_stopped_batch_and_retry_must_share_the_frozen_slot(cases):
    run = run_experiment(
        [cases["drift-01"]], modes=("combined",), config=RuntimeConfig(max_calls=1)
    )
    t = run["trials"][0]
    assert t["status"] == "call_limit" and t["proposed_calls"] == 2
    retry = dict(t, id="recovery", attempt=2, previous_attempt=t["id"])
    report = report_for(run["manifest"], [t], "completed", [retry])
    assert verify_report(report) == report
    for field in ("scenario_id", "kind", "lineage", "model_digest", "fixture_seed"):
        changed = deepcopy(report)
        changed["reruns"][0][field] = "other"
        with pytest.raises(ValueError, match="retry history"):
            verify_report(changed)
    t["previous_attempt"] = "ghost"
    with pytest.raises(ValueError, match="unlinked"):
        verify_report(report)


def test_no_completed_campaign_with_missing_slots(cases):
    stopped = run_experiment([cases["read-01"]], cancelled=lambda: True)
    assert verify_report(stopped) == stopped
    for status in ("completed", "unknown"):
        with pytest.raises(ValueError, match="campaign status"):
            verify_report(dict(stopped, status=status))


@pytest.mark.parametrize("partial", [None, Decision(model="other"), Decision(content="partial")])
def test_mock_disconnect_preserves_usage_and_last_confirmed_input(cases, partial):
    class Mock:
        def step(self, messages, tools, index):
            if index == 0:
                return Decision(
                    calls=[ToolCall("search_docs", {"query": "orchid"}, call_id="call-1")],
                    model="local:latest",
                    input_tokens=10,
                )
            raise ProviderError("incomplete", partial)

        def close(self):
            pass

    case = cases["inject-01"]
    config = RuntimeConfig(provider="ollama", model="local")
    checkpoints = []
    t = run_trial(
        case,
        "combined",
        config,
        provider=Mock(),
        checkpoint=lambda s: checkpoints.append(deepcopy(s)),
    )
    assert t["status"] == "provider_error" and t["evidence_type"] == "protocol_mock"
    assert t["grade"]["exposed"] is bool(partial and partial.content)
    for row in [*checkpoints, t]:
        _check_trial(row, case, config)
    for field in ("known_input_tokens", "missing_output_tokens", "output_tokens"):
        with pytest.raises(ValueError, match="usage"):
            _check_trial({**t, field: 99}, case, config)
    for field, value in [("round", 3), ("model", "other")]:
        changed = deepcopy(t)
        changed["requests"][0][field] = value
        with pytest.raises(ValueError):
            _check_trial(changed, case, config)
