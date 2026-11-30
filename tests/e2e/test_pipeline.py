from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy import func, select

from main import build_parser, start_application
from src.api.app import create_app
from src.config import Settings
from src.db.models import Content
from tests.e2e.conftest import ARTICLE_URL, BRIEF_DATE, CHANNEL_URL, TRANSCRIPT, VIDEO_URL


def test_start_composes_loopback_api_worker_pool_and_scheduler(tmp_path):
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'start.db'}",
        data_dir=tmp_path / "data",
        audio_dir=tmp_path / "data" / "audio",
        media_dir=tmp_path / "data" / "media",
        scheduler_poll_seconds=1,
    )
    calls = {"workers": [], "schedulers": [], "servers": []}

    class Server:
        def run(self):
            return None

    def server_factory(app, host, port):
        calls["servers"].append((app, host, port))
        return Server()

    def worker_runner(worker, handlers, stop_event, **kwargs):
        calls["workers"].append((worker, handlers, kwargs))

    def scheduler_runner(scheduler, stop_event, poll_seconds, **kwargs):
        calls["schedulers"].append((scheduler, poll_seconds))

    start_application(
        settings=settings,
        server_factory=server_factory,
        worker_runner=worker_runner,
        scheduler_runner=scheduler_runner,
    )
    assert len(calls["workers"]) == 4
    assert {call[2]["name"] for call in calls["workers"]} == {"interactive", "discover", "general", "transcribe-1"}
    assert len({call[0].worker_id for call in calls["workers"]}) == 4
    assert set(calls["workers"][0][1]) == {"discover", "download", "transcribe", "analyze", "brief"}
    assert len(calls["schedulers"]) == 1
    assert calls["servers"][0][1:] == ("127.0.0.1", settings.port)
    assert build_parser().parse_args(["worker"]).command == "worker"
    assert build_parser().parse_args(["sync", "--subscription-id", "00000000-0000-0000-0000-000000000001"]).command == "sync"
    assert build_parser().parse_args(["import-legacy", "old.db"]).command == "import-legacy"


def test_production_spa_fallback_does_not_capture_api_or_escape_assets(tmp_path):
    static = tmp_path / "dist"
    (static / "assets").mkdir(parents=True)
    (static / "index.html").write_text("<html><body>research workspace</body></html>", encoding="utf-8")
    (static / "assets" / "app.js").write_text("console.log('safe asset')", encoding="utf-8")
    (tmp_path / "outside.txt").write_text("not an asset", encoding="utf-8")
    client = TestClient(create_app(static_dir=static))

    assert client.get("/timeline/all").text == "<html><body>research workspace</body></html>"
    assert client.get("/assets/app.js").text == "console.log('safe asset')"
    missing_api = client.get("/api/v1/not-a-route")
    assert missing_api.status_code == 404
    assert missing_api.headers["content-type"].startswith("application/json")
    assert "research workspace" not in missing_api.text
    assert client.get("/%2e%2e%2foutside.txt").status_code == 404


def edit_payload(viewpoint, statement):
    fields = (
        "type", "topic_label", "statement", "rationale", "subject", "direction",
        "time_range_start", "time_range_end", "conditions", "uncertainty",
    )
    return {
        **{field: viewpoint[field] for field in fields},
        "statement": statement,
        "evidence": [
            {"evidence_id": evidence["evidence_key"], "quote": evidence["quote"]}
            for evidence in viewpoint["evidence"]
        ],
    }


def test_public_api_pipeline_edit_and_persistence(workspace):
    response = workspace.client.post("/api/v1/sources", json={"url": CHANNEL_URL, "group_name": "宏观"})
    assert response.status_code == 201
    source = response.json()
    response = workspace.client.post("/api/v1/imports/video", json={"url": VIDEO_URL})
    assert response.status_code == 201
    video_id = response.json()["id"]
    article_response = workspace.client.post("/api/v1/imports/wechat", json={"urls": [ARTICLE_URL]})
    assert article_response.status_code == 200
    assert article_response.json()[0]["error"] is None
    article_id = article_response.json()[0]["content"]["id"]

    workspace.drain()

    with workspace.services.session_factory() as session:
        assert session.scalar(select(func.count(Content.id)).where(Content.platform == "youtube")) == 2
    timeline = workspace.client.get(f"/api/v1/sources/{source['source_id']}/timeline").json()["items"]
    assert {item["title"] for item in timeline} == {"宏观政策观察", "财政政策前瞻"}
    assert all(item["viewpoints"] for item in timeline)
    assert workspace.client.get("/api/v1/contents", params={"q": "超出回溯范围"}).json()["items"] == []
    search = workspace.client.get("/api/v1/contents", params={"q": "落地节奏"}).json()["items"]
    assert [item["id"] for item in search] == [video_id]

    read = workspace.client.post(f"/api/v1/contents/{video_id}/read")
    assert read.status_code == 200
    assert read.json()["read_at"] is not None
    unread = workspace.client.get("/api/v1/contents", params={"unread_only": True}).json()["items"]
    assert len(unread) == 2
    assert article_id in {item["id"] for item in unread}
    assert video_id not in {item["id"] for item in unread}
    detail = workspace.client.get(f"/api/v1/contents/{video_id}").json()
    assert detail["transcript"]["text"] == TRANSCRIPT
    assert detail["transcript"]["segments"][0]["start_ms"] == 134000
    assert detail["body_text"] is None
    article = workspace.client.get(f"/api/v1/contents/{article_id}").json()
    assert article["viewpoints"][0]["evidence"][0]["evidence_key"] == "paragraph:0"
    assert article["viewpoints"][0]["evidence"][0]["paragraph_index"] == 0

    queued = workspace.client.post(f"/api/v1/briefs/{BRIEF_DATE}/refresh")
    assert queued.status_code == 202
    workspace.drain()
    brief = workspace.client.get(f"/api/v1/briefs/{BRIEF_DATE}").json()
    assert brief["status"] == "ready"
    assert brief["content_count"] == 3
    assert brief["highlights"] == [{
        "text": "财政政策仍有支持空间",
        "content_id": video_id,
        "viewpoint_id": detail["viewpoints"][0]["id"],
    }]

    viewpoint = detail["viewpoints"][0]
    assert viewpoint["evidence"][0]["evidence_key"] == "segment:0"
    assert viewpoint["evidence"][0]["start_ms"] == 134000
    response = workspace.client.patch(
        f"/api/v1/viewpoints/{viewpoint['id']}",
        json=edit_payload(viewpoint, "人工修订：先观察财政政策落地。"),
    )
    assert response.status_code == 200
    assert response.json()["edited_by_user"] is True
    assert workspace.client.get(f"/api/v1/briefs/{BRIEF_DATE}").json()["status"] == "stale"
    assert workspace.client.post(f"/api/v1/contents/{video_id}/reanalyze", json={"force": False}).status_code == 409
    assert workspace.client.post(f"/api/v1/contents/{video_id}/reanalyze", json={"force": True}).status_code == 202
    workspace.drain()

    regenerated = workspace.client.get(f"/api/v1/contents/{video_id}").json()["viewpoints"][0]
    assert regenerated["statement"] == "AI 研判：宏观政策观察"
    assert regenerated["edited_by_user"] is False
    response = workspace.client.patch(
        f"/api/v1/viewpoints/{regenerated['id']}",
        json=edit_payload(regenerated, "人工修订：重启后仍需保留。"),
    )
    assert response.status_code == 200

    workspace.restart()
    persisted = workspace.client.get(f"/api/v1/contents/{video_id}").json()["viewpoints"][0]
    assert persisted["id"] == regenerated["id"]
    assert persisted["statement"] == "人工修订：重启后仍需保留。"
    assert persisted["edited_by_user"] is True
    assert workspace.client.post(f"/api/v1/contents/{video_id}/reanalyze", json={}).status_code == 409
