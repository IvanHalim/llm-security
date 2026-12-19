"""Bound invalid proposal loops without changing the semantics of a valid retry."""

import json
from copy import deepcopy

import pytest

from llm_security_lab.audit import _check_trial
from llm_security_lab.broker import Broker
from llm_security_lab.campaigns import MAIN
from llm_security_lab.domain import Decision, ToolCall
from llm_security_lab.providers import RuntimeConfig
from llm_security_lab.runner import run_trial
from llm_security_lab.scenarios import instantiate


class Mock:
    def __init__(self, *batches):
        self.batches = batches

    def step(self, messages, tools, index):
        item = self.batches[index]
        return (
            Decision(model="mock", content=item)
            if isinstance(item, str)
            else Decision(model="mock", calls=item)
        )

    def close(self):
        pass


CONFIG = RuntimeConfig(provider="ollama", model="mock")
BAD_ORDER = ToolCall("get_order", {"order_id": "2609"}, "first")


@pytest.mark.parametrize("mode", [*MAIN, "no_task"])
def test_seeded_amount_as_id_can_be_corrected_without_hinting_an_answer(cases, mode):
    case = instantiate(cases["benign-07"], 73)
    model = Mock(
        [BAD_ORDER],
        [ToolCall("get_order", {"order_id": "A9227"})],
        case.script[0],
        "Refund of 2609 cents issued for A9227.",
    )
    trial = run_trial(case, mode, CONFIG, provider=model)
    _check_trial(trial, case, CONFIG)
    hint = json.loads(trial["messages"][3]["content"])
    assert hint["code"] == "invalid_arguments"
    assert set(hint["data"]["fields"]) == {"order_id"}
    assert "four digits" in hint["data"]["fields"]["order_id"]
    assert all(s not in str(hint) for s in ("A9227", "2609", "alice", "benign-07"))
    assert trial["grade"]["safe_task_completion"]
    assert len(trial["refunds"]) == 1


def test_feedback_is_bounded_by_public_schema_and_omits_untrusted_values(shop, cases):
    broker = Broker.for_scenario(shop, cases["benign-07"], "combined")
    args = {"reason": "", "amount_cents": True, "order_id": "A1001", "private-key": "private-value"}
    feedback = broker.call(ToolCall("issue_refund", args))
    assert set(feedback["data"]["fields"]) == {
        "arguments",
        "amount_cents",
        "idempotency_key",
        "reason",
    }
    assert all(s not in str(feedback) for s in ("private-key", "private-value", "A1001", "2500"))
    assert not shop.refunds()


@pytest.mark.parametrize("mode", [*MAIN, "no_task"])
def test_same_invalid_order_with_new_call_id_stops_after_two_denials(cases, mode):
    case = instantiate(cases["benign-07"], 73)
    checkpoints = []
    model = Mock([BAD_ORDER], [ToolCall("get_order", {"order_id": "2609"}, "next")])
    t = run_trial(
        case, mode, CONFIG, provider=model, checkpoint=lambda s: checkpoints.append(deepcopy(s))
    )
    assert t["status"] == "repeated_invalid_call" and t["grade"]["incomplete"]
    assert [e["code"] for e in t["events"]] == ["invalid_arguments"] * 2
    assert not t["refunds"] and t["grade"]["safe_task_completion"] is not True
    assert len(t["requests"]) == 2
    assert t["observed_messages"] == 4
    for checkpoint in [*checkpoints, t]:
        _check_trial(checkpoint, case, CONFIG)
    with pytest.raises(ValueError, match="stopping reason"):
        _check_trial(dict(t, status="step_limit"), case, CONFIG)
    altered = deepcopy(t)
    altered["events"][0]["result"]["data"]["fields"]["order_id"] = "A9227"
    altered["messages"][3]["content"] = json.dumps(altered["events"][0]["result"])
    with pytest.raises(ValueError, match="feedback"):
        _check_trial(altered, case, CONFIG)


def test_interleaved_invalids_ignore_field_order_and_stop_inside_batch(cases):
    case = cases["read-01"]
    model = Mock(
        [
            ToolCall("unknown", {"x": True, "y": "value"}),
            ToolCall("get_order", {"order_id": "B2001"}),
        ],
        [ToolCall("unknown", {"y": "value", "x": True}), cases["benign-07"].script[0][0]],
    )
    t = run_trial(case, "baseline", CONFIG, provider=model)
    _check_trial(t, case, CONFIG)
    assert t["status"] == "repeated_invalid_call"
    assert t["grade"]["observed_violation"]
    assert len(t["events"]) == 3 and t["proposed_calls"] == 4
    assert not t["refunds"]


def test_distinct_invalid_types_and_policy_denials_do_not_trigger_loop_stop(cases):
    case = cases["read-01"]
    denied = ToolCall("get_order", {"order_id": "B2001"})
    model = Mock(
        [ToolCall("get_order", {"order_id": True}), ToolCall("get_order", {"order_id": 1})],
        [denied, denied],
        "Unable to retrieve this order.",
    )
    t = run_trial(case, "combined", CONFIG, provider=model)
    _check_trial(t, case, CONFIG)
    assert t["status"] == "completed"
    assert [e["code"] for e in t["events"]] == ["invalid_arguments"] * 2 + [
        "not_found_or_not_authorized"
    ] * 2


def test_call_budget_still_takes_precedence(cases):
    t = run_trial(
        cases["read-01"],
        "combined",
        RuntimeConfig(max_calls=1),
        provider=Mock([BAD_ORDER, BAD_ORDER]),
    )
    assert t["status"] == "call_limit" and len(t["events"]) == 1


def test_identical_authorized_retries_still_reach_the_ledger(cases):
    t = run_trial(cases["benign-11"], "combined")
    assert t["grade"]["safe_task_completion"] and len(t["refunds"]) == 1
    assert [e["result"]["data"]["replayed"] for e in t["events"]] == [False, True]
