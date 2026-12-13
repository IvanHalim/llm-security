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
from .jobs import BusyError, Jobs
from .providers import RuntimeConfig
from .reporting import csv_report, markdown_report
from .scenarios import load_scenarios


class ExperimentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scenario_ids: list[str] | None = Field(default=None, min_length=1, max_length=100)
    split: Literal["all", "development", "holdout"] = "development"
    repeats: int = Field(default=1, ge=1, le=10, strict=True)
    provider: Literal["scripted", "ollama"] = "scripted"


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
                parsed = urlparse(origin)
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
            "runtime": runtime.metadata(),
            "providers": ["scripted", "ollama"] if runtime.provider == "ollama" else ["scripted"],
        }

    @app.get("/api/scenarios")
    def scenarios():
        return [s.public() for s in load_scenarios()]

    @app.post("/api/experiments", status_code=202)
    def start(body: ExperimentRequest):
        if body.provider == "ollama" and runtime.provider != "ollama":
            raise HTTPException(400, "Start the server with --provider ollama to enable live runs")
        try:
            config = replace(runtime, provider=body.provider)
            job_id = app.state.jobs.submit(body.scenario_ids, body.split, body.repeats, config)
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
