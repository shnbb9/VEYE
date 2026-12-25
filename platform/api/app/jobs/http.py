"""The scheduled jobs behind one private HTTP address (owner, 25 Dec 2026).

Cloud Scheduler (one of its free jobs) calls POST /run every 15 minutes on a
small Cloud Run service of its own, billed only while a request runs. That
service is never public: Cloud Run's own IAM admits only the scheduler's
identity. This module adds a second lock: it answers nothing unless
VEYE_MAINTENANCE_HTTP=true, so the ordinary API image never grows this door.

    uvicorn app.jobs.http:app --host 0.0.0.0 --port 8080

The jobs run one after another in SCHEDULE order, each recording its own run
(ScheduledJobRun), exactly as `python -m app.jobs run all` does; one failing
never stops the next. The answer says which ran and how, never their data.
"""

from __future__ import annotations

import os

from fastapi import FastAPI, HTTPException

from app.db import registry  # noqa: F401 — this process imports no routes, so no models either
from app.db.session import SessionLocal
from app.jobs.runner import SCHEDULE, run_job

app = FastAPI(title="VEYE maintenance", docs_url=None, redoc_url=None, openapi_url=None)


def _enabled() -> bool:
    return os.environ.get("VEYE_MAINTENANCE_HTTP", "").strip().lower() == "true"


@app.get("/health")
def health() -> dict:
    if not _enabled():
        raise HTTPException(status_code=404)
    return {"status": "ok"}


@app.post("/run")
def run_all() -> dict:
    if not _enabled():
        raise HTTPException(status_code=404)
    results: list[dict] = []
    failed = False
    for job in SCHEDULE:
        try:
            record = run_job(SessionLocal, job, triggered_by="scheduler")
        except Exception as exc:  # noqa: BLE001 — reported, and the next job still runs
            results.append({"job": job, "status": "error", "error": type(exc).__name__})
            failed = True
            continue
        results.append({"job": job, "status": record.status})
        failed = failed or record.status != "ok"
    if failed:
        # A 500 makes the scheduler's run show as failed, so alerting sees it.
        raise HTTPException(status_code=500, detail={"jobs": results})
    return {"jobs": results}
