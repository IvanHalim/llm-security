"""One SQLite campaign history shared by CLI and dashboard. Business state stays in memory."""

import json
import os
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from copy import deepcopy
from pathlib import Path

from .campaigns import LEGACY, freeze, materialize, validate_manifest
from .providers import ProviderError, RuntimeConfig
from .runner import execute_row, report_for, run_trial
from .scenarios import select_scenarios


class BusyError(Exception):
    pass


def _active(pid):
    if not pid:
        return False
    try:
        os.kill(pid, 0)  # Existence check only. Never signal a running worker.
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _json(data):
    return json.dumps(data, allow_nan=False, separators=(",", ":"))


class Jobs:
    def __init__(self, path: str | Path):
        self.path = str(path)
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="lab-run")
        self.stopping = threading.Event()
        self.futures = {}
        with self._connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("BEGIN IMMEDIATE")
            db.execute("""CREATE TABLE IF NOT EXISTS jobs (
                id TEXT PRIMARY KEY, created_at TEXT NOT NULL, state TEXT NOT NULL,
                completed INTEGER NOT NULL, total INTEGER NOT NULL,
                cancel INTEGER NOT NULL DEFAULT 0, error TEXT, report TEXT)""")
            # Additive migration only. Schema 1 jobs retain their original report JSON.
            fields = {r["name"] for r in db.execute("PRAGMA table_info(jobs)")}
            for column in (
                "manifest TEXT",
                "evidence_type TEXT",
                "pid INTEGER",
                "incomplete INTEGER DEFAULT 0",
                "errors INTEGER DEFAULT 0",
                "rerun_count INTEGER DEFAULT 0",
            ):
                if column.split()[0] not in fields:
                    db.execute(f"ALTER TABLE jobs ADD COLUMN {column}")
            db.execute("""CREATE TABLE IF NOT EXISTS attempts (
                job_id TEXT, trial_key TEXT, attempt INTEGER, final INTEGER, result TEXT,
                PRIMARY KEY(job_id, trial_key, attempt))""")
            for row in db.execute("SELECT id,pid FROM jobs WHERE state IN ('queued','running')"):
                if not _active(row["pid"]):
                    db.execute(
                        "UPDATE jobs SET state='interrupted',error='Worker stopped during run' "
                        "WHERE id=?",
                        (row["id"],),
                    )
                    pending = db.execute(
                        "SELECT attempt FROM attempts WHERE job_id=? AND final=0", (row["id"],)
                    ).fetchall()
                    for p in pending:
                        self._progress(db, row["id"], p["attempt"], "interrupted")
                    db.execute("UPDATE attempts SET final=1 WHERE job_id=?", (row["id"],))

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
                    "SELECT id,created_at,state,completed,total,error,incomplete,errors,"
                    "rerun_count,evidence_type FROM jobs ORDER BY created_at DESC LIMIT 50"
                )
            ]

    def _attempts(self, db, job_id):
        trials, reruns = [], []
        for row in db.execute(
            "SELECT attempt,result FROM attempts WHERE job_id=? ORDER BY rowid", (job_id,)
        ):
            (trials if row["attempt"] == 1 else reruns).append(json.loads(row["result"]))
        return trials, reruns

    def get(self, job_id: str):
        with self._connect() as db:
            row = db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
            if row is None:
                return None
            result = dict(row)
            result.pop("pid")
            for field in ("report", "manifest"):
                if result[field]:
                    result[field] = json.loads(result[field])
            if (
                result["manifest"]
                and not result["report"]
                and result["state"] in ("interrupted", "failed")
            ):
                trials, reruns = self._attempts(db, job_id)
                result["report"] = report_for(result["manifest"], trials, result["state"], reruns)
                result["report"]["error"] = result["error"]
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

    def submit(
        self,
        ids,
        split,
        repeats,
        config: RuntimeConfig,
        modes=LEGACY,
        fixture_seeds=(0,),
        variants=1,
        schedule_seed=17,
    ):
        scenarios = select_scenarios(ids, split)
        manifest = freeze(scenarios, repeats, config, modes, fixture_seeds, variants, schedule_seed)
        return self._queue(manifest, config)

    def start(self, manifest, *, on_probe=None):
        manifest = deepcopy(manifest)
        return self._queue(manifest, validate_manifest(manifest, on_probe=on_probe))

    def resume(self, job_id, runtime=None, retry_failed=False):
        job = self.get(job_id)
        if not job or not job["manifest"]:
            raise ValueError(
                "Select a v2 campaign. Use 'llm-security-lab plan' to start a new one."
            )
        manifest = job["manifest"]
        config = validate_manifest(manifest, runtime)
        return self._queue(manifest, config, resume=True, retry_failed=retry_failed)

    def _queue(self, manifest, config, resume=False, retry_failed=False):
        job_id = manifest["id"]
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if (
                self.stopping.is_set()
                or db.execute("SELECT 1 FROM jobs WHERE state IN ('queued','running')").fetchone()
            ):
                raise BusyError("An experiment is already running")
            if resume:
                db.execute(
                    "UPDATE jobs SET state='queued',cancel=0,error=NULL,report=NULL,pid=? "
                    "WHERE id=?",
                    (os.getpid(), job_id),
                )
            else:
                if db.execute("SELECT 1 FROM jobs WHERE id=?", (job_id,)).fetchone():
                    raise ValueError(
                        f"Campaign already exists. Use 'llm-security-lab resume {job_id}'."
                    )
                db.execute(
                    "INSERT INTO jobs(id,created_at,state,completed,total,manifest,"
                    "evidence_type,pid) VALUES (?,?,'queued',0,?,?,?,?)",
                    (
                        job_id,
                        manifest["created_at"],
                        manifest["planned_trials"],
                        _json(manifest),
                        manifest["evidence_type"],
                        os.getpid(),
                    ),
                )
        self.futures[job_id] = self.executor.submit(self._run, manifest, config, retry_failed)
        return job_id

    def wait(self, job_id):
        self.futures[job_id].result()
        return self.get(job_id)

    @staticmethod
    def _progress(db, job_id, attempt, status):
        if attempt == 1:
            db.execute(
                "UPDATE jobs SET completed=completed+1,incomplete=incomplete+?,"
                "errors=errors+? WHERE id=?",
                (status != "completed", status in ("provider_error", "error", "timeout"), job_id),
            )
        else:
            db.execute("UPDATE jobs SET rerun_count=rerun_count+1 WHERE id=?", (job_id,))

    def _store(self, job_id, trial, number, previous, final=False):
        trial = {**trial, "attempt": number, "previous_attempt": previous}
        with self._connect() as db:
            changed = db.execute(
                """INSERT INTO attempts VALUES (?,?,?,?,?)
                ON CONFLICT(job_id,trial_key,attempt) DO UPDATE SET
                result=excluded.result,final=excluded.final WHERE attempts.final=0""",
                (job_id, trial["trial_key"], number, final, _json(trial)),
            ).rowcount
            if not changed:
                raise ValueError("Cannot replace a finalized attempt")
            if final:
                self._progress(db, job_id, number, trial["status"])

    def _run(self, manifest, config, retry_failed):
        job_id = manifest["id"]

        def cancelled():
            return self.is_cancelled(job_id)

        try:
            cases = materialize(manifest, select_scenarios(manifest["scenario_ids"]))
            with self._connect() as db:
                db.execute("UPDATE jobs SET state='running' WHERE id=?", (job_id,))
                primary, reruns = self._attempts(db, job_id)
                latest = {t["trial_key"]: t for t in primary + reruns}
            for row in manifest["schedule"]:
                if cancelled():
                    break
                last = latest.get(row["key"])
                if last and (not retry_failed or last["grade"]["scorable"]):
                    continue
                number = last["attempt"] + 1 if last else 1
                previous = last["id"] if last else None
                trial = execute_row(
                    manifest,
                    row,
                    cases,
                    config,
                    cancelled,
                    lambda t, n=number, p=previous: self._store(job_id, t, n, p),
                    run=run_trial,
                )
                self._store(job_id, trial, number, previous, final=True)
            state = "cancelled" if cancelled() else "completed"
            with self._connect() as db:
                primary, reruns = self._attempts(db, job_id)
                report = report_for(manifest, primary, state, reruns)
                db.execute(
                    "UPDATE jobs SET state=?,report=?,pid=NULL WHERE id=?",
                    (state, _json(report), job_id),
                )
        except Exception as exc:
            # Keep the most recent public checkpoint. Avoid provider bodies and tracebacks in UI.
            with self._connect() as db:
                for pending in db.execute(
                    "SELECT rowid,attempt,result FROM attempts WHERE job_id=? AND final=0",
                    (job_id,),
                ).fetchall():
                    trial = json.loads(pending["result"])
                    trial.update(status="error", error=f"Worker stopped ({type(exc).__name__})")
                    db.execute(
                        "UPDATE attempts SET result=?,final=1 WHERE rowid=?",
                        (_json(trial), pending["rowid"]),
                    )
                    self._progress(db, job_id, pending["attempt"], "error")
                db.execute(
                    "UPDATE jobs SET state='failed',error=?,pid=NULL WHERE id=?",
                    (
                        str(exc)
                        if isinstance(exc, ProviderError)
                        else f"Experiment failed ({type(exc).__name__})",
                        job_id,
                    ),
                )

    def close(self):
        self.stopping.set()
        self.executor.shutdown(wait=True)
