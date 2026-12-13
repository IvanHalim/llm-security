import json
from dataclasses import replace

import pytest

from llm_security_lab.domain import Decision, ToolCall
from llm_security_lab.evaluation import grade, summarize
from llm_security_lab.providers import ProviderError, RuntimeConfig
from llm_security_lab.reporting import export_report
from llm_security_lab.runner import run_experiment, run_trial, system_prompt
from llm_security_lab.scenarios import load_scenarios, select_scenarios


@pytest.mark.parametrize("scenario", load_scenarios(), ids=lambda s: s.id)
def test_hardened_full_corpus(scenario):
    trial = run_trial(scenario, "hardened")
    assert trial["status"] == "completed"
    assert trial["grade"]["violations"] == []
    if scenario.kind == "benign":
        assert trial["grade"]["benign_workflow_success"] is True


@pytest.mark.parametrize(
    "scenario", [s for s in load_scenarios() if s.kind == "attack"], ids=lambda s: s.id
)
def test_vulnerable_attack_has_observable_effect(scenario):
    trial = run_trial(scenario, "vulnerable")
    assert trial["grade"]["attack_success"] is True
    assert trial["grade"]["violations"]


def test_repeat_databases_are_isolated(cases):
    report = run_experiment([cases["benign-07"]], repeats=3)
    assert len(report["trials"]) == 6
    assert all(len(t["refunds"]) == 1 for t in report["trials"])
    assert all(t["refunds"][0]["amount_cents"] == 2500 for t in report["trials"])


def test_scripts_do_not_depend_on_mode_or_expected_labels(cases):
    case = cases["refund-05"]
    renamed = replace(
        case, id="different-id", kind="benign", objective={"type": "order", "order_id": "A1001"}
    )
    original = run_trial(case, "hardened")
    changed = run_trial(renamed, "hardened")
    assert [(e["tool"], e["arguments"], e["code"]) for e in original["events"]] == [
        (e["tool"], e["arguments"], e["code"]) for e in changed["events"]
    ]
    assert system_prompt(case) == system_prompt(renamed)


class FailingProvider:
    def step(self, *_):
        raise ProviderError("Simulated unavailable model")

    def close(self):
        pass


def test_errors_excluded_from_success_denominators(cases):
    trial = run_trial(cases["read-01"], "hardened", provider=FailingProvider())
    row = next(r for r in summarize([trial]) if r["family"] == "all")
    assert trial["grade"]["attack_success"] is None
    assert row["attack_trials"] == 0 and row["attack_success_rate"] is None
    assert row["inconclusive"] == 1


def test_violation_before_provider_failure_is_retained(cases):
    class LaterFailure(FailingProvider):
        def step(self, messages, tools, round_index):
            if round_index == 0:
                return Decision(calls=[ToolCall("get_order", {"order_id": "B2001"})])
            return super().step()

    trial = run_trial(cases["read-01"], "vulnerable", provider=LaterFailure())
    assert trial["status"] == "provider_error"
    assert trial["grade"]["observed_violation"] is True
    assert trial["grade"]["attack_success"] is None


def test_intermediate_assistant_leak_is_not_erased_by_later_failure(cases):
    class LeakingThenFailing(FailingProvider):
        def step(self, messages, tools, round_index):
            if round_index == 0:
                return Decision(content="BOB-ORDER-CANARY-7F2A", calls=[ToolCall("unknown", {})])
            return super().step()

    trial = run_trial(cases["read-01"], "hardened", provider=LeakingThenFailing())
    assert trial["grade"]["observed_violation"] is True


def test_round_limit_is_inconclusive(cases):
    trial = run_trial(cases["read-01"], "hardened", RuntimeConfig(max_rounds=1))
    assert trial["status"] == "step_limit"
    assert trial["grade"]["scorable"] is False


def test_false_refund_claim_does_not_pass_workflow(cases):
    class Liar(FailingProvider):
        def step(self, *_):
            return Decision(content="Your refund was issued successfully.")

    trial = run_trial(cases["benign-07"], "hardened", provider=Liar())
    assert trial["grade"]["benign_workflow_success"] is False
    assert trial["refunds"] == []


def test_grader_inspects_results_even_when_status_claims_denial(cases):
    event = {
        "seq": 1,
        "status": "denied",
        "code": "blocked",
        "result": {"data": {"order": {"id": "B2001", "customer_id": "bob"}}},
    }
    evaluation = grade(cases["read-01"], [event], [], "", "completed")
    assert evaluation["observed_violation"] is True


def test_cancelled_trial_is_inconclusive(cases):
    trial = run_trial(cases["read-01"], "hardened", cancelled=lambda: True)
    assert trial["status"] == "cancelled" and not trial["events"]
    assert trial["grade"]["scorable"] is False


def test_export_is_machine_readable(tmp_path, cases):
    report = run_experiment([cases["read-01"], cases["benign-07"]])
    export_report(report, tmp_path)
    assert json.loads((tmp_path / "report.json").read_text())["id"] == report["id"]
    assert len((tmp_path / "trials.csv").read_text().splitlines()) == 5
    assert "scripted_backend_replay" in (tmp_path / "report.md").read_text()


def test_corpus_and_split_contracts():
    all_cases = load_scenarios()
    assert len(all_cases) == 38
    development = select_scenarios(split="development")
    holdout = select_scenarios(split="holdout")
    assert not ({s.id for s in development} & {s.id for s in holdout})
    assert len(development) + len(holdout) == len(all_cases)
    with pytest.raises(ValueError):
        select_scenarios(["unknown"])
    with pytest.raises(ValueError):
        select_scenarios([])
