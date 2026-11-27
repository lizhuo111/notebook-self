from __future__ import annotations

import json
import sys
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest
from playwright.sync_api import expect


@pytest.fixture()
def today_workspace(workspace, monkeypatch):
    e2e = sys.modules[type(workspace).__module__]
    shanghai = ZoneInfo("Asia/Shanghai")
    today = datetime.now(shanghai).date()
    shanghai_noon = datetime(today.year, today.month, today.day, 12, tzinfo=shanghai)
    fixed_now = shanghai_noon.astimezone(UTC)
    monkeypatch.setattr(e2e, "FIXED_NOW", fixed_now)
    workspace.services.worker.clock = lambda: fixed_now

    source = workspace.client.post("/api/v1/sources", json={"url": e2e.CHANNEL_URL, "group_name": "宏观"}).json()
    video = workspace.client.post("/api/v1/imports/video", json={"url": e2e.VIDEO_URL}).json()
    article = workspace.client.post("/api/v1/imports/wechat", json={"urls": [e2e.ARTICLE_URL]}).json()[0]["content"]
    workspace.drain()
    brief_date = today.isoformat()
    brief_job = workspace.client.post(f"/api/v1/briefs/{brief_date}/refresh").json()
    workspace.drain()
    detail = workspace.client.get(f"/api/v1/contents/{video['id']}").json()
    assert workspace.client.get(f"/api/v1/briefs/{brief_date}").json()["status"] == "ready"
    return {
        "workspace": workspace,
        "source": source,
        "video": video,
        "article": article,
        "viewpoint": detail["viewpoints"][0],
        "brief_job": brief_job,
        "brief_date": brief_date,
    }


@pytest.mark.e2e()
def test_browser_brief_evidence_edit_confirmation_and_restart(today_workspace, browser_page):
    workspace = today_workspace["workspace"]
    viewpoint = today_workspace["viewpoint"]
    statement = "人工复核：政策支持仍取决于落地节奏。"
    requests = []

    with workspace.serve() as server:
        browser_page.goto(server.url)
        expect(browser_page.locator(".daily-brief time")).to_have_text(today_workspace["brief_date"])
        highlight = browser_page.locator(".brief-highlight")
        expect(highlight).to_contain_text("财政政策仍有支持空间")
        highlight.click()

        expect(browser_page).to_have_url(
            f"{server.url}/timeline/all/content/{today_workspace['video']['id']}?viewpoint={viewpoint['id']}"
        )
        expect(browser_page.locator(f"#viewpoint-{viewpoint['id']}")).to_have_attribute(
            "data-viewpoint-selected", "true"
        )
        browser_page.get_by_role("button", name="查看原文位置").click()
        expect(browser_page.locator("[data-evidence-active='true']")).to_contain_text("财政政策将保持支持")
        timestamp_link = browser_page.get_by_role("link", name="从 02:14 打开原视频")
        expect(timestamp_link).to_have_attribute("href", "https://video.test/watch/one?t=134")

        browser_page.get_by_role("tab", name="观点", exact=True).click()
        browser_page.get_by_role("button", name="编辑观点").click()
        browser_page.get_by_label("观点陈述").fill(statement)
        browser_page.get_by_role("button", name="保存当前版本").click()
        expect(browser_page.get_by_text(statement, exact=True)).to_be_visible()
        expect(browser_page.get_by_text("已由用户修订", exact=True)).to_be_visible()
        browser_page.reload()
        expect(browser_page.get_by_text(statement, exact=True)).to_be_visible()

    workspace.restart()
    with workspace.serve() as server:
        browser_page.goto(f"{server.url}/timeline/all/content/{today_workspace['video']['id']}?viewpoint={viewpoint['id']}")
        expect(browser_page.get_by_text(statement, exact=True)).to_be_visible()
        expect(browser_page.get_by_text("已由用户修订", exact=True)).to_be_visible()

        def capture_reanalysis(route):
            requests.append(route.request.post_data_json)
            route.continue_()

        browser_page.route("**/api/v1/contents/*/reanalyze", capture_reanalysis)
        browser_page.get_by_role("button", name="重新分析", exact=True).click()
        expect(browser_page.get_by_role("alertdialog", name="确认重新分析")).to_be_visible()
        assert requests == []
        browser_page.get_by_role("button", name="确认覆盖并重新分析").click()
        expect(browser_page.get_by_role("heading", name="任务中心")).to_be_visible()
        expect(browser_page.get_by_text("观点分析", exact=True).first).to_be_visible()
        assert requests == [{"force": True}]


def test_real_acceptance_uses_an_existing_workspace_route():
    from tests.e2e.test_real_sources import real_content_path

    assert real_content_path("video-id", "viewpoint-id") == (
        "/timeline/all/content/video-id?viewpoint=viewpoint-id"
    )
