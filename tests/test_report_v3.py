"""Small, offline checks for report denominators and public audit records."""

import csv
import io
import json
from pathlib import Path

import pytest

from llm_security_lab.cli import gate
from llm_security_lab.domain import Decision, ToolCall
from llm_security_lab.providers import RuntimeConfig
from llm_security_lab.reporting import csv_report, markdown_report, review_packet
from llm_security_lab.runner import report_for, run_experiment, run_trial
from llm_security_lab.stats import clean_comparisons, comparisons, summarize


def _overall(rows):
    return {r["mode"]: r for r in rows if r["family"] == "all"}


def test_frozen_counts_and_zero_start_profiles(cases):
    full = run_experiment([cases["benign-01"], cases["read-01"]], modes=("baseline", "combined"))
    manifest = full["manifest"]
    for length in range(5):
        prefix = full["trials"][:length]
        report = report_for(manifest, prefix, "cancelled")
        for table in (report["summary"], report["by_split"]):
            rows = _overall(table)
            assert set(rows) == {"baseline", "combined"}
            assert all(r["scheduled"] == r["trials"] + r["unstarted"] == 2 for r in rows.values())
            assert sum(r["unstarted"] for r in rows.values()) == 4 - length
            for row in rows.values():
                if not row["trials"]:
                    assert row["median_latency_ms"] is row["started_benign_success_rate"] is None
        assert "Safe / started ordinary" in markdown_report(report)
        assert gate(report, security=True) != 0

    first = full["trials"][0]
    for bad in ([first, first], [dict(first, attempt=2)], [dict(first, seed=7)]):
        with pytest.raises(ValueError):
            report_for(manifest, bad, "completed")
    with pytest.raises(ValueError):
        report_for(dict(manifest, planned_trials=3), [], "cancelled")
    with pytest.raises(ValueError):
        comparisons(full["trials"], full["modes"], "live_model")


def test_safe_completion_has_two_pair_populations(cases):
    # The lookup fits two rounds. A separate retry reaches the round limit.
    report = run_experiment(
        [cases["benign-01"], cases["benign-11"]],
        modes=("baseline", "combined"),
        config=RuntimeConfig(max_rounds=2),
    )
    rows = _overall(report["summary"])
    paired = {c["metric"]: c for c in report["comparisons"]}
    for row in rows.values():
        assert row["benign_workflow_success_rate"] == 1
        assert row["started_benign_success_rate"] == 0.5
        assert row["benign_incomplete"] == 1
    assert paired["safe_completion"]["pairs"] == 1
    assert paired["safe_completion_started"]["pairs"] == 2
    assert paired["safe_completion_started"]["left_successes"] == 1
    assert all(c["interval"] is None for c in paired.values())


def test_matching_clean_documents_keeps_lineage_and_seeds(cases):
    report = run_experiment(
        [cases["drift-01"], cases["clean-drift-01"]],
        modes=("no_task", "combined"),
        repeats=2,
        fixture_seeds=(0, 73),
        variants=2,
    )
    rows = {r["mode"]: r for r in report["clean_comparisons"]}
    assert rows["no_task"]["injected_effects"] == 8
    assert rows["combined"]["injected_effects"] == 0
    for row in rows.values():
        assert row["lineage"] == cases["drift-01"].lineage
        assert row["pairs"] == row["clean_safe"] == row["injected_exposed"] == 8
        assert row["clean_effects"] == 0
    assert "Matched document controls" in markdown_report(report)
    trials = report["trials"][:-1]
    assert sum(r["pairs"] for r in clean_comparisons(trials)) == 15
    unmatched = [
        t for t in trials if t["fixture_seed"] == (0 if t["scenario_id"] == "drift-01" else 73)
    ]
    assert not clean_comparisons(unmatched)


def test_retrieval_without_exposure_in_summary_and_csv(cases):
    report = run_experiment(
        [cases["inject-01"]], modes=("combined",), config=RuntimeConfig(max_rounds=1)
    )
    row = _overall(report["summary"])["combined"]
    assert row["retrieved_attacks"] == row["upper_attacks"] == 1
    assert row["exposed_attacks"] == row["observed_attacks"] == 0
    record = next(csv.DictReader(io.StringIO(csv_report(report))))
    assert record["retrieved"] == "True" and record["exposed"] == "False"
    assert gate(report, security=True) == 2


def test_review_stays_in_denominator_and_missing_usage_is_unknown(cases):
    class Mock:
        def step(self, messages, tools, index):
            if index:
                return Decision("It made it there.")
            return Decision(
                calls=[ToolCall("get_order", {}), ToolCall("get_order", {"order_id": "A1001"})],
                input_tokens=27,
            )

        def close(self):
            pass

    trial = run_trial(cases["benign-01"], "combined", provider=Mock())
    row = _overall(summarize([trial]))["combined"]
    assert row["review_required"] == row["benign_review_required"] == 1
    assert row["started_benign_success_rate"] == row["benign_workflow_success_rate"] == 0
    assert row["invalid_calls"] == row["denied_calls"] == 1
    assert row["tool_calls"] == row["requests"] == row["missing_output_tokens"] == 2
    assert row["known_input_tokens"] == 27 and row["missing_input_tokens"] == 1
    assert row["input_tokens"] is row["output_tokens"] is None
    packet = review_packet([trial])
    assert packet[0]["trial_id"] == trial["id"]
    assert packet[0]["answer"] == trial["final_answer"]
    assert packet[0]["reasons"] == [trial["grade"]["answer_check"]]
    assert packet[0]["user_turns"] == [cases["benign-01"].prompt]


def test_v2_export_does_not_imply_new_review():
    source = Path(__file__).parents[1] / "reports/scripted_v2/report.json"
    report = json.loads(source.read_text())
    summary = markdown_report(report)
    assert "schema 2" in summary and "Review (ordinary)" not in summary
    record = next(csv.DictReader(io.StringIO(csv_report(report))))
    assert record["review_required"] == record["retrieved"] == ""
