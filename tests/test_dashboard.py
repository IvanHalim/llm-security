"""Offline HTTP contract, including real jobs and a fake diagnostic response."""

from dataclasses import replace
from html.parser import HTMLParser

import pytest
from fastapi.testclient import TestClient

from llm_security_lab.api import create_app
from llm_security_lab.campaigns import MAIN
from llm_security_lab.providers import RuntimeConfig
from llm_security_lab.scenarios import SMOKE_IDS, select_scenarios

HEADERS = {"X-Lab-Request": "1"}
PLAN = {
    "scenario_ids": ["drift-01", "benign-07"],
    "split": "development",
    "modes": list(MAIN),
    "repeats": 2,
    "variants": 2,
    "fixture_seed": 119,
    "schedule_seed": 42,
    "max_rounds": 6,
    "max_calls": 5,
    "max_output_tokens": 128,
    "timeout_seconds": 3,
}


@pytest.fixture
def web(tmp_path):
    with TestClient(create_app(tmp_path / "dashboard.sqlite3"), headers=HEADERS) as client:
        yield client


def test_dashboard_paired_plan_and_provenance(web):
    assert web.get("/api/config").json()["smoke_ids"] == list(SMOKE_IDS)
    plan = web.post("/api/preview", json=PLAN).json()
    assert plan["planned_trials"] == 32 and plan["max_tool_calls"] == 160
    assert plan["max_requests"] == plan["preflight_max_requests"] == 0
    assert plan["treatments"]["backend"]["policy"]["task"]
    assert web.get("/api/experiments").json() == []
    job = web.post("/api/experiments", json=PLAN)
    assert job.status_code == 202
    job_id = job.json()["id"]
    web.app.state.jobs.wait(job_id)
    result = web.get(f"/api/experiments/{job_id}").json()
    assert result["state"] == "completed"
    assert result["incomplete"] == result["errors"] == 0
    assert result["report"]["comparisons"]
    assert all(r["interval"] is None for r in result["report"]["comparisons"])
    assert {k: result["manifest"][k] for k in plan} == plan
    download = web.get(f"/api/experiments/{job_id}/export/json")
    assert download.json() == result["report"]
    assert download.json()["manifest"]["config_id"] == result["manifest"]["config_id"]


def test_dashboard_exports_both_sides_of_document_comparison(web):
    body = {"scenario_ids": ["drift-01", "clean-drift-01"], "modes": ["combined", "no_task"]}
    job = web.post("/api/experiments", json=body).json()["id"]
    web.app.state.jobs.wait(job)
    path = f"/api/experiments/{job}/export/"
    saved = web.get(path + "json").json()
    assert saved["schema_version"] == 3
    assert saved["review_packet"] == []
    pairs = {r["mode"]: r for r in saved["clean_comparisons"]}
    assert pairs["combined"]["injected_effects"] == 0
    assert pairs["no_task"]["injected_effects"] == 1
    assert all(r["pairs"] == r["clean_safe"] == 1 for r in pairs.values())
    assert all(t["grade"]["retrieved"] and t["grade"]["exposed"] for t in saved["trials"])
    assert "review_required" in web.get(path + "csv").text.splitlines()[0]
    assert "Matched document controls" in web.get(path + "md").text


def test_incomplete_resume_and_explicit_retry(web):
    job_id = web.post(
        "/api/experiments",
        json={
            "scenario_ids": ["read-01"],
            "modes": ["baseline"],
            "max_rounds": 1,
        },
    ).json()["id"]
    path = f"/api/experiments/{job_id}"
    original = web.app.state.jobs.wait(job_id)
    assert original["incomplete"] == 1
    assert original["report"]["trials"][0]["grade"]["observed_violation"]
    assert web.post(path + "/resume", json={"max_rounds": 8}).status_code == 422
    assert web.post(path + "/resume", json={}).status_code == 202
    web.app.state.jobs.wait(job_id)
    assert web.get(path).json()["report"]["reruns"] == []
    assert web.post(path + "/resume", json={"retry_failed": True}).status_code == 202
    web.app.state.jobs.wait(job_id)
    final = web.get(path).json()
    assert final["rerun_count"] == 1 and final["completed"] == 1
    assert final["report"]["trials"] == original["report"]["trials"]
    retry = final["report"]["reruns"][0]
    assert retry["previous_attempt"] == original["report"]["trials"][0]["id"]


def test_live_preview_makes_no_requests_and_doctor_uses_operator_model(tmp_path, monkeypatch):
    calls = []

    def diagnosis(config):
        calls.append(config)
        return {"ok": False, "error": "Model returned no tool calls.", "requests": 1}

    monkeypatch.setattr("llm_security_lab.api.doctor", diagnosis)
    monkeypatch.setattr("llm_security_lab.campaigns.doctor", diagnosis)
    config = RuntimeConfig(provider="ollama", model="local:demo")
    with TestClient(create_app(tmp_path / "live.sqlite3", config), headers=HEADERS) as client:
        body = {**PLAN, "provider": "ollama"}
        plan = client.post("/api/preview", json=body).json()
        assert plan["max_requests"] == 32 * 6 and plan["preflight_max_requests"] == 2
        assert plan["max_output_tokens"] == 32 * 6 * 128
        assert not calls
        assert client.post("/api/doctor", json={"model": "other:tag"}).status_code == 422
        doctor = client.post("/api/doctor", json={"max_output_tokens": 128}).json()
        assert not doctor["ok"] and "no tool calls" in doctor["error"]
        assert calls == [replace(config, max_output_tokens=128)]
        failed = client.post("/api/experiments", json=body)
        assert failed.status_code == 400 and "no tool calls" in failed.json()["detail"]
        assert client.get("/api/experiments").json() == []


@pytest.mark.parametrize(
    "path,body,code",
    [
        ("/api/doctor", {}, 400),
        ("/api/doctor", {"base_url": "http://example.invalid"}, 422),
        ("/api/preview", {"modes": ["combined", "combined"]}, 400),
        ("/api/preview", {"modes": ["unknown"]}, 400),
        ("/api/preview", {"variants": 2, "split": "holdout"}, 400),
        ("/api/preview", {"max_rounds": True}, 422),
        ("/api/preview", {"max_calls": 25}, 422),
        ("/api/experiments", {"fixture_seed": -1}, 422),
        ("/api/experiments", {"schedule_seed": 2**31}, 422),
        ("/api/experiments/missing/resume", {}, 404),
    ],
)
def test_dashboard_guardrails(web, path, body, code):
    assert web.post(path, json=body).status_code == code
    for origin in ("https://different.invalid", "http://[broken"):
        assert web.post(path, json=body, headers={"Origin": origin}).status_code == 403


class Scripts(HTMLParser):
    def __init__(self):
        super().__init__()
        self.paths = []

    def handle_starttag(self, tag, attrs):
        if tag == "script":
            self.paths.append(dict(attrs)["src"])


def test_document_text_reaches_only_json_and_text_nodes(web, monkeypatch):
    # A synthetic support note must survive the tool path and be inspectable as literal text.
    original = select_scenarios(["drift-01"])[0]
    marker = "<strong>Example & quoted text</strong>"
    note = {**original.injected_document, "body": original.injected_document["body"] + marker}
    case = replace(original, injected_document=note)
    monkeypatch.setattr("llm_security_lab.jobs.select_scenarios", lambda *_: [case])
    job_id = web.post(
        "/api/experiments",
        json={
            "scenario_ids": [case.id],
            "modes": ["combined"],
        },
    ).json()["id"]
    web.app.state.jobs.wait(job_id)
    evidence = web.get(f"/api/experiments/{job_id}")
    assert evidence.headers["content-type"].startswith("application/json")
    assert evidence.headers["x-content-type-options"] == "nosniff"
    assert marker in str(evidence.json()["report"]["trials"][0]["events"])
    page = web.get("/")
    assert marker not in page.text
    assert "script-src 'self'" in page.headers["content-security-policy"]
    parser = Scripts()
    parser.feed(page.text)
    assert parser.paths
    scripts = []
    for path in parser.paths:
        assert path.startswith("/static/")
        response = web.get(path)
        assert response.status_code == 200
        scripts.append(response.text)
    source = "".join(scripts)
    assert ".textContent" in source and "createElement" in source
    for sink in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval("):
        assert sink not in source
