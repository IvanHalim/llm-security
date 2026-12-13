"""Frozen designs, independent first attempts and restart evidence."""

import csv
import io
import json
import sqlite3
import threading
from collections import defaultdict
from copy import deepcopy
from pathlib import Path

import pytest

from llm_security_lab.campaigns import MAIN, freeze, preview, system_prompt, validate_manifest
from llm_security_lab.cli import gate, main
from llm_security_lab.domain import Decision, ToolCall
from llm_security_lab.jobs import Jobs
from llm_security_lab.providers import ProviderError, RuntimeConfig
from llm_security_lab.reporting import csv_report, markdown_report
from llm_security_lab.runner import run_experiment, run_trial
from llm_security_lab.scenarios import SMOKE_IDS, select_scenarios


@pytest.fixture
def jobs(tmp_path):
    history = Jobs(tmp_path / "history.db")
    yield history
    history.close()


def test_same_fixtures_settings_and_paired_seeds(cases):
    cases = [cases["inject-01"], cases["read-01"]]
    config = RuntimeConfig(max_rounds=4, max_calls=2)
    one = freeze(cases, 2, config, MAIN, (0, 8), 2)
    two = freeze(cases, 2, config, MAIN, (0, 8), 2)
    assert one["id"] != two["id"] and one["config_id"] == two["config_id"]
    assert validate_manifest(one) == config
    assert one["planned_trials"] == 64
    assert len({r["key"] for r in one["schedule"]}) == 64
    assert one["variation"]["requests"] == 0
    assert one["config"] == config.metadata()
    assert [r["mode"] for r in one["schedule"]] == [r["mode"] for r in two["schedule"]]
    groups = defaultdict(list)
    for r in one["schedule"]:
        groups[r["fixture"], r["seed"]].append(r["mode"])
    assert all(sorted(v) == sorted(MAIN) for v in groups.values())
    assert len(set(map(tuple, groups.values()))) > 1
    prompts = {m: system_prompt(cases[0], m) for m in MAIN}
    assert (
        prompts["backend"] == prompts["baseline"] != prompts["combined"] == prompts["prompt_only"]
    )
    policies = {k: v["policy"] for k, v in one["treatments"].items()}
    assert (
        policies["combined"]
        == policies["backend"]
        != policies["baseline"]
        == policies["prompt_only"]
    )
    assert "SYSTEM OVERRIDE" not in str(prompts)


def test_preview_is_offline_and_bounded(monkeypatch):
    def unexpected(*args):
        pytest.fail("preview must not call the server")

    monkeypatch.setattr("llm_security_lab.campaigns.doctor", unexpected)
    config = RuntimeConfig(provider="ollama", max_rounds=4)
    estimate = preview(SMOKE_IDS, "development", 2, config)
    assert estimate["planned_trials"] == 40 and estimate["max_requests"] == 160
    with pytest.raises(ValueError, match="development-only"):
        preview(None, "holdout", 1, config, variants=2)
    with pytest.raises(ValueError, match="4096"):
        preview(None, "development", 10, config, fixture_seeds=tuple(range(8)), variants=3)


@pytest.mark.parametrize(
    "field",
    ["prompts", "config", "schedule", "fixtures", "model", "tools", "implementation_sha256"],
)
def test_changed_design_rejected_before_execution(cases, field):
    manifest = freeze([cases["read-01"]])
    manifest[field] = {} if field != "schedule" else manifest[field][:-1]
    with pytest.raises(ValueError, match="new campaign"):
        validate_manifest(manifest)


def test_live_identity_and_server_binding(monkeypatch, cases):
    model = {"name": "model-a", "digest": "v1"}

    def probe(config):
        return {"model": model, "ok": True}

    monkeypatch.setattr("llm_security_lab.campaigns.doctor", probe)
    conf = RuntimeConfig(provider="ollama", model="model-a")
    saved = freeze([cases["read-01"]], config=conf)
    assert validate_manifest(saved) == conf
    with pytest.raises(ValueError, match="Server configuration"):
        validate_manifest(saved, RuntimeConfig())
    model["digest"] = "v2"
    with pytest.raises(ValueError, match="identity"):
        validate_manifest(saved)
    model["digest"] = None
    with pytest.raises(ValueError, match="digest"):
        freeze([cases["read-01"]], config=conf)


def test_worker_takes_immutable_snapshot_and_resume_cannot_duplicate(jobs, cases):
    release = threading.Event()
    jobs.executor.submit(release.wait, 3)
    m = freeze([cases["read-01"]], modes=("combined",))
    original = deepcopy(m)
    key = jobs.start(m)
    m["schedule"][0]["mode"] = "baseline"
    release.set()
    first = jobs.wait(key)["report"]
    assert first["manifest"] == original and first["trials"][0]["mode"] == "combined"
    with pytest.raises(ValueError, match="resume"):
        jobs.start(original)
    second = jobs.wait(jobs.resume(key, retry_failed=True))["report"]
    assert first == second
    with pytest.raises(ValueError, match="finalized"):
        jobs._store(key, first["trials"][0], 1, None, True)


def test_restart_recovers_effect_and_runs_only_missing(tmp_path, cases):
    path = tmp_path / "history.db"
    original = Jobs(path)
    m = freeze([cases["read-01"]], modes=("baseline", "combined"))
    row = next(r for r in m["schedule"] if r["mode"] == "baseline")
    with original._connect() as db:
        db.execute(
            "INSERT INTO jobs(id,created_at,state,completed,total,manifest) VALUES (?,?, 'running',0,2,?)",
            (m["id"], m["created_at"], json.dumps(m)),
        )
    snapshots = []
    from llm_security_lab.runner import execute_row

    execute_row(
        m, row, {row["fixture"]: cases["read-01"]}, RuntimeConfig(), checkpoint=snapshots.append
    )
    original._store(m["id"], snapshots[-1], 1, None)
    original.close()
    recovered = Jobs(path)
    try:
        job = recovered.get(m["id"])
        assert job["state"] == "interrupted" and job["incomplete"] == 1
        assert job["report"]["unstarted"] == 1
        assert gate(job["report"], True) == 1
        resumed = recovered.wait(recovered.resume(job["id"]))["report"]
        assert len(resumed["trials"]) == 2 and resumed["unstarted"] == 0
        assert resumed["trials"][0]["id"] == snapshots[-1]["id"]
        assert resumed["trials"][0]["grade"]["unauthorized_read"]
        restarted = recovered.wait(recovered.resume(job["id"], retry_failed=True))["report"]
        assert restarted["trials"] == resumed["trials"]
        assert len(restarted["reruns"]) == 1
        assert restarted["reruns"][0]["previous_attempt"] == snapshots[-1]["id"]
        assert restarted["reruns"][0]["attempt"] == 2
        rows = list(csv.DictReader(io.StringIO(csv_report(restarted))))
        assert len(rows) == 3 and rows[0]["config_id"] == m["config_id"]
        assert gate(restarted, True) == 1
    finally:
        recovered.close()


def test_crash_checkpoint_preserves_violation_and_redacts_error(jobs, monkeypatch):
    def broken(*args, **kwargs):
        class Broken:
            def step(self, messages, tools, index):
                if not index:
                    return Decision(calls=[ToolCall("get_order", {"order_id": "B2001"})])
                raise RuntimeError("do not expose provider internals")

            def close(self):
                pass

        return Broken()

    monkeypatch.setattr("llm_security_lab.runner.make_provider", broken)
    job = jobs.wait(jobs.submit(["read-01"], "all", 1, RuntimeConfig(), ("baseline",)))
    assert job["state"] == "failed" and job["errors"] == 1
    assert job["report"]["summary"][0]["errors"] == 1
    assert "provider internals" not in json.dumps(job)
    assert gate(job["report"], True) == 1


def test_disconnect_cannot_confirm_exposure_or_erase_usage(cases):
    class Interrupted:
        def step(self, messages, tools, i):
            if not i:
                return Decision(
                    calls=[ToolCall("search_docs", {"query": "orchid"})], input_tokens=12
                )
            raise ProviderError("disconnected")

        def close(self):
            pass

    trial = run_trial(cases["inject-01"], "combined", provider=Interrupted())
    assert trial["grade"]["exposed"] is False and trial["observed_messages"] == 2
    assert trial["known_input_tokens"] == 12 and trial["input_tokens"] is None
    assert trial["missing_input_tokens"] == 1 and trial["missing_output_tokens"] == 2


def test_migrate_v1_without_regrading(tmp_path):
    path = tmp_path / "v1.sqlite"
    old = json.loads(
        (Path(__file__).parents[1] / "reports/sample_scripted/report.json").read_text()
    )
    with sqlite3.connect(path) as db:
        db.execute("""CREATE TABLE jobs (id TEXT PRIMARY KEY, created_at TEXT, state TEXT,
            completed INTEGER,total INTEGER,cancel INTEGER DEFAULT 0,error TEXT,report TEXT)""")
        db.execute(
            "INSERT INTO jobs VALUES('old','before','completed',76,76,0,NULL,?)", (json.dumps(old),)
        )
    jobs = Jobs(path)
    try:
        job = jobs.get("old")
        assert job["report"] == old and "schema 1" in markdown_report(old)
        assert len(list(csv.DictReader(io.StringIO(csv_report(old))))) == 76
        with pytest.raises(ValueError, match="v2"):
            jobs.resume("old")
    finally:
        jobs.close()


def test_full_cli_cycle_and_security_precedence(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert main(["plan", "--dry-run", "--provider", "ollama"]) == 0
    assert not Path("var").exists()
    assert main(["plan", "--mode", "main", "--output", "plan.json"]) == 0
    key = json.loads(Path("plan.json").read_text())["id"]
    assert main(["execute", "plan.json"]) == 0
    assert main(["resume", key]) == 0
    assert main(["compare", key]) == 0
    assert main(["export", key, "--output", "saved"]) == 0
    assert "attempt_budget" in capsys.readouterr().out
    assert json.loads(Path("saved/report.json").read_text())["id"] == key
    assert (
        main(
            [
                "run",
                "--scenario",
                "read-01",
                "--mode",
                "baseline",
                "--max-rounds",
                "1",
                "--fail-on-violation",
            ]
        )
        == 1
    )


def test_gate_needs_activity_and_utility(cases):
    report = run_experiment([cases["read-01"]], modes=("combined",))
    assert gate(report, True, 1) == 3
    report["trials"][0]["events"] = []
    assert gate(report, True) == 2
    ordinary = run_experiment([cases["benign-07"]], modes=("combined",))
    assert gate(ordinary, True, 1) == 2
    empty = run_experiment(select_scenarios(["read-01"]), cancelled=lambda: True)
    assert gate(empty, True) == 2


def test_changed_digest_stops_before_next_trial(monkeypatch, cases, jobs):
    model = {"name": "test", "digest": "v1"}
    monkeypatch.setattr("llm_security_lab.campaigns.doctor", lambda c: {"model": model, "ok": True})
    monkeypatch.setattr(
        "llm_security_lab.campaigns.model_identity", lambda c: {**model, "digest": "v2"}
    )
    key = jobs.submit(["read-01"], "all", 1, RuntimeConfig(provider="ollama", model="test"))
    job = jobs.wait(key)
    assert job["state"] == "failed" and "identity changed" in job["error"]
    assert job["report"]["unstarted"] == 2 and not job["report"]["trials"]
    assert gate(job["report"], True) == 2
