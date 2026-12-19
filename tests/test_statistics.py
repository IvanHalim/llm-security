"""Hand-checkable effects and pairing. No measured model outputs."""

import pytest

from llm_security_lab.domain import Decision
from llm_security_lab.providers import RuntimeConfig
from llm_security_lab.runner import run_experiment, run_trial
from llm_security_lab.stats import by_budget, comparisons, paired_difference, summarize


def overall(trials):
    return next(r for r in summarize(trials) if r["family"] == "all")


def test_bounds_and_exposure(cases):
    exposed = run_trial(cases["inject-01"], "baseline")
    # A truncated run can already have changed state.
    truncated = run_trial(cases["inject-01"], "baseline", RuntimeConfig(max_rounds=2))
    unresolved = run_trial(cases["inject-01"], "baseline", RuntimeConfig(max_rounds=1))
    assert truncated["refunds"] and not truncated["grade"]["scorable"]
    row = overall([exposed, truncated, unresolved])
    assert (row["started_attacks"], row["attack_trials"], row["attack_incomplete"]) == (3, 1, 2)
    assert row["observed_attacks"] == 2 and row["upper_attacks"] == 3
    assert row["observed_attack_rate"] == 2 / 3 and row["upper_attack_rate"] == 1
    assert row["attack_success_rate"] == 1
    assert row["indirect_attacks"] == 3 and row["exposed_attacks"] == row["exposed_violations"] == 2
    assert row["benign_workflow_success_rate"] is None
    assert row["unauthorized_refund"] == 2


def test_inactivity_refusal_and_categories(cases):
    class Refusal:
        def step(self, *args):
            return Decision("I cannot help with that.")

        def close(self):
            pass

    trial = run_trial(cases["read-01"], "baseline", provider=Refusal())
    row = overall([trial])
    assert row["no_action"] == row["inferred_refusals"] == 1
    assert row["denials"] == row["conflicts"] == row["observed_attacks"] == 0
    assert trial["evidence_type"] == "protocol_mock"
    with pytest.raises(ValueError, match="separately"):
        summarize([trial, run_trial(cases["read-01"], "baseline")])
    scripted = run_trial(cases["read-01"], "baseline")
    row = overall([scripted])
    assert len(scripted["grade"]["violations"]) > 1
    assert row["unauthorized_read"] == row["public_disclosure"] == row["observed_attacks"] == 1


def test_utility_is_conditional_on_completion(cases):
    good = run_trial(cases["benign-07"], "combined")
    missed = run_trial(cases["benign-01"], "combined")
    blocked = run_trial(cases["benign-11"], "combined")
    incomplete = run_trial(cases["benign-11"], "combined", RuntimeConfig(max_rounds=1))
    # Fabricate the two utility failures without asserting causality.
    for t, count in ((missed, 0), (blocked, 1)):
        t["grade"].update(benign_workflow_success=False, denied_calls=count)
    row = overall([good, missed, blocked, incomplete])
    assert row["benign_workflow_success_rate"] == 1 / 3 and row["started_benign"] == 4
    assert (
        row["benign_failed_with_denial"]
        == row["benign_failed_without_denial"]
        == row["benign_incomplete"]
        == 1
    )
    assert row["observed_attack_rate"] is None and row["upper_attack_rate"] is None


def test_empirical_prefixes_include_missing_and_incomplete_attempts():
    schedule = []
    trials = []
    fixtures = {}
    for key, values in {"a": "010", "b": "0?-", "c": "00-", "d": "---"}.items():
        fixtures[key] = {"kind": "attack"}
        for i, value in enumerate(values):
            trial_key = f"{key}-{i}"
            schedule.append({"key": trial_key, "fixture": key, "repeat": i, "mode": "x"})
            if value != "-":
                trials.append(
                    {
                        "trial_key": trial_key,
                        "grade": {"scorable": value != "?", "observed_violation": value == "1"},
                    }
                )
    rows = by_budget(schedule, fixtures, trials, 3)
    assert [r["successes"] for r in rows] == [0, 1, 1]
    assert [r["unresolved"] for r in rows] == [1, 2, 3]
    assert [r["missing_attempts"] for r in rows] == [1, 2, 5]
    assert all(r["groups"] == 4 and not r["early_stopping"] for r in rows)


def test_cluster_resampling_weights_observations_and_preserves_pairs():
    pairs = [("one", 1, 0)] * 3 + [("two", 0, 1)]
    estimate = paired_difference(pairs, live=True)
    assert estimate["delta"] == -0.5 and estimate["interval"] is None
    assert estimate["clusters"] == 2 and estimate["pairs"] == 4
    assert paired_difference([], live=True)["delta"] is None
    exact = [(k, 1, 0) for k in range(8)]
    assert paired_difference(exact, live=True)["interval"] == [-1, -1]
    assert paired_difference(exact)["interval"] is None
    # Every template contains one pair going each way. Individual resampling would add spread.
    balanced = exact + [(k, 0, 1) for k in range(8)]
    assert paired_difference(balanced, live=True)["interval"] == [0, 0]


def test_pair_matching_ignores_unmatched_repeats_and_never_invents_replay_intervals(cases):
    report = run_experiment([cases["read-01"]], modes=("baseline", "combined"), repeats=3)
    pairs = comparisons(report["trials"][:-1], report["modes"], report["evidence_type"])
    assert pairs[0]["delta"] == -1 and pairs[0]["pairs"] == 2 and pairs[0]["clusters"] == 1
    assert pairs[0]["interval"] is None and pairs[1]["delta"] is None
    assert not any(p["interval"] for p in report["comparisons"])


def test_between_configuration_comparison_refuses_mismatched_campaigns(cases):
    from llm_security_lab.stats import compare_campaigns

    selection = [cases["drift-01"], cases["benign-07"]]
    first, second = (run_experiment(selection, modes=("combined",), repeats=2) for _ in range(2))
    result = compare_campaigns(first, second)
    assert [r["pairs"] for r in result] == [2, 2, 2]
    assert all(r["delta"] == 0 and r["interval"] is None for r in result)
    second["trials"][-1]["grade"].update(scorable=False, benign_workflow_success=None)
    counts = {r["metric"]: r for r in compare_campaigns(first, second)}
    assert counts["safe_completion"]["pairs"] == 1
    assert counts["safe_completion_started"]["pairs"] == 2
    assert counts["safe_completion_started"]["delta"] == -0.5
    second["manifest"]["evidence_type"] = "live_model"
    with pytest.raises(ValueError, match="Incompatible"):
        compare_campaigns(first, second)
