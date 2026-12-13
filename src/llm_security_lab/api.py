"""Loopback experiment dashboard. Identity selection is a lab fixture, not production login."""

import json
from contextlib import asynccontextmanager
from dataclasses import replace
from importlib.resources import files
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import __version__
from .campaigns import preview
from .jobs import BusyError, Jobs
from .providers import RuntimeConfig, doctor
from .reporting import csv_report, markdown_report
from .scenarios import CORPUS_VERSION, SMOKE_IDS, load_scenarios


class Budgets(BaseModel):
    """The web client can vary limits. Only the operator can configure a model or endpoint."""

    model_config = ConfigDict(extra="forbid", strict=True)
    max_rounds: int | None = Field(default=None, ge=1, le=16)
    max_calls: int | None = Field(default=None, ge=1, le=24)
    max_output_tokens: int | None = Field(default=None, ge=32, le=4096)
    timeout_seconds: float | None = Field(default=None, ge=1, le=300)

    def configure(self, runtime, provider):
        if provider == "ollama" and runtime.provider != "ollama":
            raise ValueError("Start the server with --provider ollama to enable live runs")
        limits = self.model_dump(include=set(Budgets.model_fields), exclude_none=True)
        return replace(runtime, provider=provider, **limits)


class ExperimentRequest(Budgets):
    scenario_ids: list[str] | None = Field(default=None, min_length=1, max_length=100)
    split: Literal["all", "development", "holdout"] = "development"
    repeats: int = Field(default=1, ge=1, le=10)
    provider: Literal["scripted", "ollama"] = "scripted"
    # Keep the original API default pair for v1 clients. The dashboard sends explicit profiles.
    modes: list[str] = Field(default=["vulnerable", "hardened"], min_length=1, max_length=9)
    fixture_seed: int = Field(default=0, ge=0, le=2**31 - 1)
    variants: int = Field(default=1, ge=1, le=3)
    schedule_seed: int = Field(default=17, ge=0, le=2**31 - 1)

    def arguments(self, runtime):
        return (
            self.scenario_ids,
            self.split,
            self.repeats,
            self.configure(runtime, self.provider),
            tuple(self.modes),
            (self.fixture_seed,),
            self.variants,
            self.schedule_seed,
        )


class ResumeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    retry_failed: bool = False


def create_app(
    database_path: str | Path = "var/lab.sqlite3", runtime: RuntimeConfig | None = None
) -> FastAPI:
    runtime = runtime or RuntimeConfig()

    @asynccontextmanager
    async def lifespan(app):
        app.state.jobs = Jobs(database_path)
        yield
        app.state.jobs.close()

    app = FastAPI(
        title="LLM Security Lab",
        version=__version__,
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
    )
    app.add_middleware(
        TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "[::1]", "testserver"]
    )

    @app.middleware("http")
    async def browser_boundary(request: Request, call_next):
        if request.method in {"POST", "PUT", "DELETE", "PATCH"}:
            origin = request.headers.get("origin")
            if request.headers.get("x-lab-request") != "1":
                return Response("Missing lab request header", status_code=403)
            if origin:
                try:
                    parsed = urlparse(origin)
                except ValueError:
                    return Response("Invalid origin", status_code=403)
                expected = urlparse(str(request.base_url))
                if (parsed.scheme, parsed.netloc) != (expected.scheme, expected.netloc):
                    return Response("Cross-origin mutations are not allowed", status_code=403)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = "no-store"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
            "connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
        )
        return response

    static = Path(str(files("llm_security_lab").joinpath("static")))
    app.mount("/static", StaticFiles(directory=static), name="static")

    @app.get("/")
    def home():
        return FileResponse(static / "index.html")

    @app.get("/api/docs", include_in_schema=False)
    def api_docs():
        # Offline documentation: the default Swagger page depends on CDN assets and inline JS.
        return FileResponse(static / "api.html")

    @app.get("/api/health")
    def health():
        return {"status": "ok", "version": __version__}

    @app.get("/api/config")
    def config():
        return {
            "version": __version__,
            "corpus_version": CORPUS_VERSION,
            "smoke_ids": SMOKE_IDS,
            "runtime": runtime.metadata(),
            "providers": ["scripted", "ollama"] if runtime.provider == "ollama" else ["scripted"],
        }

    @app.get("/api/scenarios")
    def scenarios():
        return [s.public() for s in load_scenarios()]

    @app.post("/api/doctor")
    def check(body: Budgets):
        """Run a benign protocol check using the operator-selected model only."""
        try:
            config = body.configure(runtime, "ollama")
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return doctor(config)

    @app.post("/api/preview")
    def plan(body: ExperimentRequest):
        """Validate and estimate the campaign without contacting a model or creating a job."""
        try:
            return preview(*body.arguments(runtime))
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/api/experiments", status_code=202)
    def start(body: ExperimentRequest):
        try:
            job_id = app.state.jobs.submit(*body.arguments(runtime))
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        except BusyError as exc:
            raise HTTPException(409, str(exc)) from exc
        return {"id": job_id}

    @app.get("/api/experiments")
    def experiments():
        return app.state.jobs.list()

    def get_job(job_id):
        result = app.state.jobs.get(job_id)
        if result is None:
            raise HTTPException(404, "Experiment not found")
        return result

    @app.get("/api/experiments/{job_id}")
    def experiment(job_id: str):
        return get_job(job_id)

    @app.post("/api/experiments/{job_id}/cancel")
    def cancel(job_id: str):
        get_job(job_id)
        app.state.jobs.cancel(job_id)
        return {"cancel_requested": True}

    @app.post("/api/experiments/{job_id}/resume", status_code=202)
    def resume(job_id: str, body: ResumeRequest):
        get_job(job_id)
        try:
            resumed = app.state.jobs.resume(job_id, runtime, retry_failed=body.retry_failed)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        except BusyError as exc:
            raise HTTPException(409, str(exc)) from exc
        return {"id": resumed}

    @app.get("/api/experiments/{job_id}/export/{format}")
    def export(job_id: str, format: Literal["json", "csv", "md"]):
        job = get_job(job_id)
        if job["report"] is None:
            raise HTTPException(409, "The report is not ready")
        report = job["report"]
        output = {
            "json": lambda: json.dumps(report, indent=2),
            "csv": lambda: csv_report(report),
            "md": lambda: markdown_report(report),
        }[format]()
        media = {"json": "application/json", "csv": "text/csv", "md": "text/markdown"}[format]
        return Response(
            output,
            media_type=media,
            headers={"Content-Disposition": f'attachment; filename="experiment.{format}"'},
        )

    return app
