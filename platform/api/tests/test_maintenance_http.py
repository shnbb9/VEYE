"""The scheduled jobs' private HTTP door (app/jobs/http.py)."""

from __future__ import annotations

from types import SimpleNamespace

from fastapi.testclient import TestClient

import app.jobs.http as maintenance


def test_the_door_is_shut_unless_the_setting_opens_it(monkeypatch):
    monkeypatch.delenv("VEYE_MAINTENANCE_HTTP", raising=False)
    client = TestClient(maintenance.app)
    assert client.get("/health").status_code == 404
    assert client.post("/run").status_code == 404
    monkeypatch.setenv("VEYE_MAINTENANCE_HTTP", "yes")       # only exactly "true" opens it
    assert client.post("/run").status_code == 404


def test_every_scheduled_job_runs_in_order_and_one_failure_does_not_stop_the_rest(monkeypatch):
    monkeypatch.setenv("VEYE_MAINTENANCE_HTTP", "true")
    ran: list[str] = []

    def fake_run(_factory, job, **kwargs):
        ran.append(job)
        assert kwargs.get("triggered_by") == "scheduler"
        if job == maintenance.SCHEDULE[0]:
            raise RuntimeError("the database went away")
        return SimpleNamespace(status="ok")

    monkeypatch.setattr(maintenance, "run_job", fake_run)
    answer = TestClient(maintenance.app).post("/run")
    assert ran == list(maintenance.SCHEDULE)
    assert answer.status_code == 500                         # the scheduler sees a failed run
    jobs = answer.json()["detail"]["jobs"]
    assert jobs[0] == {"job": maintenance.SCHEDULE[0], "status": "error", "error": "RuntimeError"}
    assert all(item["status"] == "ok" for item in jobs[1:])


def test_a_clean_run_answers_200_with_no_job_data(monkeypatch):
    monkeypatch.setenv("VEYE_MAINTENANCE_HTTP", "true")
    monkeypatch.setattr(maintenance, "run_job", lambda *_a, **_k: SimpleNamespace(status="ok", counts={"sent": 3}))
    answer = TestClient(maintenance.app).post("/run")
    assert answer.status_code == 200
    assert answer.json() == {"jobs": [{"job": job, "status": "ok"} for job in maintenance.SCHEDULE]}
