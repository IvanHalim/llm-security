import json
import threading
import time

import pytest
from fastapi.testclient import TestClient

from llm_security_lab.api import create_app
from llm_security_lab.cli import main
from llm_security_lab.jobs import Jobs
from llm_security_lab.runner import run_trial
from llm_security_lab.scenarios import load_scenarios

HEADERS = {"X-Lab-Request": "1"}


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(tmp_path / "history.sqlite3")) as client:
        yield client


def finish(client, job_id):
    for _ in range(100):
        job = client.get(f"/api/experiments/{job_id}").json()
        if job["state"] not in {"queued", "running"}:
            return job
        time.sleep(0.02)
    raise AssertionError("Job did not finish")


def test_dashboard_and_corpus(client):
    home = client.get("/")
    assert home.status_code == 200 and "Test the boundary" in home.text
    assert "frame-ancestors 'none'" in home.headers["content-security-policy"]
    assert len(client.get("/api/scenarios").json()) == len(load_scenarios()) > 38
    assert client.get("/static/app.js").status_code == 200
    assert client.get("/api/health").json()["status"] == "ok"
    docs = client.get("/api/docs")
    assert docs.status_code == 200 and "/openapi.json" in docs.text
    assert "cdn.jsdelivr" not in docs.text
    assert "/api/experiments" in client.get("/openapi.json").json()["paths"]


def test_experiment_and_download_end_to_end(client):
    response = client.post(
        "/api/experiments",
        json={"scenario_ids": ["inject-01", "benign-07"], "split": "all"},
        headers=HEADERS,
    )
    assert response.status_code == 202
    job_id = response.json()["id"]
    job = finish(client, job_id)
    assert job["state"] == "completed" and job["completed"] == job["total"] == 4
    assert len(job["report"]["trials"]) == 4
    for format in ["json", "csv", "md"]:
        download = client.get(f"/api/experiments/{job_id}/export/{format}")
        assert (
            download.status_code == 200 and "attachment" in download.headers["content-disposition"]
        )
    assert client.get("/api/experiments").json()[0]["id"] == job_id


def test_browser_mutation_boundary(client):
    assert client.post("/api/experiments", json={}).status_code == 403
    assert (
        client.post(
            "/api/experiments", json={}, headers={**HEADERS, "Origin": "https://evil.example"}
        ).status_code
        == 403
    )
    assert client.get("/api/health", headers={"Host": "evil.example"}).status_code == 400


@pytest.mark.parametrize(
    "body,code",
    [
        ({"scenario_ids": ["nope"]}, 400),
        ({"scenario_ids": []}, 422),
        ({"repeats": 0}, 422),
        ({"repeats": 11}, 422),
        ({"repeats": True}, 422),
        ({"provider": "ollama"}, 400),
        ({"base_url": "http://other-host"}, 422),
    ],
)
def test_bad_web_requests(client, body, code):
    assert client.post("/api/experiments", json=body, headers=HEADERS).status_code == code


def test_missing_report(client):
    assert client.get("/api/experiments/missing").status_code == 404
    assert (
        client.post("/api/experiments/missing/cancel", json={}, headers=HEADERS).status_code == 404
    )


def test_busy_and_cancellation(tmp_path, monkeypatch):
    entered, release = threading.Event(), threading.Event()

    def blocked(*args, **kwargs):
        entered.set()
        release.wait(3)
        return run_trial(*args, **kwargs)

    monkeypatch.setattr("llm_security_lab.jobs.run_trial", blocked)
    with TestClient(create_app(tmp_path / "history.sqlite3")) as client:
        try:
            job_id = client.post("/api/experiments", json={}, headers=HEADERS).json()["id"]
            assert entered.wait(2)
            assert client.post("/api/experiments", json={}, headers=HEADERS).status_code == 409
            assert (
                client.post(
                    f"/api/experiments/{job_id}/cancel", json={}, headers=HEADERS
                ).status_code
                == 200
            )
        finally:
            release.set()
        assert finish(client, job_id)["state"] == "cancelled"


def test_history_survives_restart(tmp_path):
    path = tmp_path / "history.sqlite3"
    with TestClient(create_app(path)) as client:
        job_id = client.post(
            "/api/experiments", json={"scenario_ids": ["read-01"]}, headers=HEADERS
        ).json()["id"]
        finish(client, job_id)
    with TestClient(create_app(path)) as client:
        assert client.get(f"/api/experiments/{job_id}").json()["report"]["trials"]


def test_crashed_job_does_not_stay_running(tmp_path):
    path = tmp_path / "history.sqlite3"
    jobs = Jobs(path)
    with jobs._connect() as db:
        db.execute(
            "INSERT INTO jobs(id,created_at,state,completed,total) VALUES ('old','2026-01-01','running',0,2)"
        )
    jobs.close()
    recovered = Jobs(path)
    try:
        assert recovered.get("old")["state"] == "interrupted"
    finally:
        recovered.close()


def test_cli_exports_and_ci_exit_codes(tmp_path, capsys, monkeypatch):
    # Running the CLI also records jobs. Keep test campaigns out of operator history.
    monkeypatch.chdir(tmp_path)
    assert (
        main(
            [
                "run",
                "--split",
                "all",
                "--mode",
                "combined",
                "--fail-on-violation",
                "--output",
                str(tmp_path / "hard"),
            ]
        )
        == 0
    )
    assert (
        main(
            [
                "run",
                "--scenario",
                "read-01",
                "--mode",
                "vulnerable",
                "--fail-on-violation",
                "--output",
                str(tmp_path / "vuln"),
            ]
        )
        == 1
    )
    assert (
        main(
            [
                "run",
                "--scenario",
                "read-01",
                "--max-rounds",
                "1",
                "--output",
                str(tmp_path / "inconclusive"),
            ]
        )
        == 2
    )
    assert (
        json.loads((tmp_path / "hard/report.json").read_text())["evidence_type"]
        == "scripted_backend_replay"
    )
    assert "inconclusive" in capsys.readouterr().out


def test_cli_list(capsys):
    assert main(["list", "--json"]) == 0
    assert len(json.loads(capsys.readouterr().out)) == len(load_scenarios()) > 38
