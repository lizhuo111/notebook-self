from __future__ import annotations

from tests.e2e.conftest import CHANNEL_URL


def test_failed_discovery_retries_after_backoff_and_restarts(workspace, monkeypatch):
    def unavailable(*args, **kwargs):
        raise RuntimeError("deterministic source outage")

    monkeypatch.setattr(workspace.source, "discover", unavailable)
    response = workspace.client.post("/api/v1/sources", json={"url": CHANNEL_URL, "group_name": "宏观"})
    job_id = response.json()["discovery_job_id"]

    for expected_attempt in range(1, 4):
        workspace.drain()
        job = workspace.client.get(f"/api/v1/jobs/{job_id}").json()
        assert job["status"] == "queued"
        assert job["attempt"] == expected_attempt
        assert job["last_error"] == "deterministic source outage"
        workspace.make_backoff_immediate()
    workspace.drain()
    failed = workspace.client.get(f"/api/v1/jobs/{job_id}").json()
    assert failed["status"] == "failed"
    assert failed["attempt"] == 4

    monkeypatch.undo()
    retried = workspace.client.post(f"/api/v1/jobs/{job_id}/retry")
    assert retried.status_code == 202
    assert retried.json()["status"] == "queued"
    workspace.restart()
    workspace.drain()

    assert workspace.client.get(f"/api/v1/jobs/{job_id}").json()["status"] == "succeeded"
    contents = workspace.client.get("/api/v1/contents").json()["items"]
    assert {item["title"] for item in contents} == {"宏观政策观察", "财政政策前瞻"}
    assert all(item["viewpoints"] for item in contents)
