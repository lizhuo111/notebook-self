from __future__ import annotations

import json

import pytest
from playwright.sync_api import expect


@pytest.mark.e2e()
def test_browser_brief_evidence_edit_confirmation_and_restart(seeded_workspace, browser_page):
    workspace = seeded_workspace["workspace"]
    viewpoint = seeded_workspace["viewpoint"]
    statement = "人工复核：政策支持仍取决于落地节奏。"
    requests = []

    with workspace.serve() as server:
        browser_page.goto(server.url)
        highlight = browser_page.locator(".brief-highlight")
        expect(highlight).to_contain_text("财政政策仍有支持空间")
        highlight.click()

        expect(browser_page).to_have_url(
            f"{server.url}/timeline/all/content/{seeded_workspace['video']['id']}?viewpoint={viewpoint['id']}"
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
        browser_page.goto(f"{server.url}/timeline/all/content/{seeded_workspace['video']['id']}?viewpoint={viewpoint['id']}")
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
        expect(browser_page.get_by_text("analyze", exact=True).first).to_be_visible()
        assert requests == [{"force": True}]


def test_real_acceptance_uses_an_existing_workspace_route():
    from tests.e2e.test_real_sources import real_content_path

    assert real_content_path("video-id", "viewpoint-id") == (
        "/timeline/all/content/video-id?viewpoint=viewpoint-id"
    )
