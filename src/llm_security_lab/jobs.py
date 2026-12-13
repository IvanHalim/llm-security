"""Persistent local experiment history with one bounded background worker."""

import json
import sqlite3
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from .providers import RuntimeConfig
from .runner import run_experiment
from .scenarios import select_scenarios


class BusyError(Exception):
    pass


class Jobs:
    def __init__(self, path: str | Path):
        self.path = str(path)
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.Lock()
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="lab-run")
        self.stopping = threading.Event()
        with self._connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("""CREATE TABLE IF NOT EXISTS jobs (
                id TEXT PRIMARY KEY, created_at TEXT NOT NULL, state TEXT NOT NULL,
                completed INTEGER NOT NULL, total INTEGER NOT NULL,
                cancel INTEGER NOT NULL DEFAULT 0, error TEXT, report TEXT)""")
            db.execute(
                "UPDATE jobs SET state='interrupted', error='Server stopped during run' "
                "WHERE state IN ('queued','running')"
            )

    @contextmanager
    def _connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def list(self):
        with self._connect() as db:
            return [
                dict(row)
                for row in db.execute(
                    "SELECT id,created_at,state,completed,total,error FROM jobs ORDER BY created_at DESC LIMIT 50"
                )
            ]

    def get(self, job_id: str):
        with self._connect() as db:
            row = db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        if row is None:
            return None
        result = dict(row)
        result["report"] = json.loads(result["report"]) if result["report"] else None
        return result

    def cancel(self, job_id: str):
        with self._connect() as db:
            db.execute(
                "UPDATE jobs SET cancel=1 WHERE id=? AND state IN ('queued','running')", (job_id,)
            )

    def is_cancelled(self, job_id: str):
        if self.stopping.is_set():
            return True
        with self._connect() as db:
            row = db.execute("SELECT cancel FROM jobs WHERE id=?", (job_id,)).fetchone()
        return bool(row and row["cancel"])

    def submit(self, ids, split, repeats, config: RuntimeConfig):
        scenarios = select_scenarios(ids, split)
        total = len(scenarios) * 2 * repeats
        job_id = str(uuid.uuid4())
        with self.lock, self._connect() as db:
            if (
                self.stopping.is_set()
                or db.execute("SELECT 1 FROM jobs WHERE state IN ('queued','running')").fetchone()
            ):
                raise BusyError("An experiment is already running")
            db.execute(
                "INSERT INTO jobs(id,created_at,state,completed,total) VALUES (?,?,?,?,?)",
                (job_id, datetime.now(UTC).isoformat(), "queued", 0, total),
            )
        self.executor.submit(self._run, job_id, scenarios, repeats, config)
        return job_id

    def _run(self, job_id, scenarios, repeats, config):
        def progress(completed, total):
            with self._connect() as db:
                db.execute(
                    "UPDATE jobs SET completed=?, total=? WHERE id=?", (completed, total, job_id)
                )

        try:
            with self._connect() as db:
                db.execute("UPDATE jobs SET state='running' WHERE id=?", (job_id,))
            report = run_experiment(
                scenarios,
                repeats=repeats,
                config=config,
                progress=progress,
                cancelled=lambda: self.is_cancelled(job_id),
            )
            with self._connect() as db:
                db.execute(
                    "UPDATE jobs SET state=?, report=? WHERE id=?",
                    (report["status"], json.dumps(report, allow_nan=False), job_id),
                )
        except Exception as exc:
            # No provider body, credential or traceback is surfaced to the web client.
            with self._connect() as db:
                db.execute(
                    "UPDATE jobs SET state='failed', error=? WHERE id=?",
                    (f"Experiment failed ({type(exc).__name__})", job_id),
                )

    def close(self):
        self.stopping.set()
        self.executor.shutdown(wait=True, cancel_futures=True)
