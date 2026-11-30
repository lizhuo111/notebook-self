import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import App from "./App";
import { workspacePath } from "./routes";
import { setupStatus } from "./test/fixtures";

const sources = [
  {
    source_id: "source-1",
    subscription_id: "subscription-1",
    platform: "youtube",
    name: "宏观观察站",
    alias: null,
    group_name: "宏观",
    enabled: true,
    canonical_url: "https://example.test/channel",
    unread_count: 3,
    last_error: null,
    last_synced_at: null,
  },
  {
    source_id: "source-2",
    subscription_id: "subscription-2",
    platform: "bilibili",
    name: "财经笔记",
    alias: null,
    group_name: "宏观",
    enabled: false,
    canonical_url: "https://example.test/space",
    unread_count: 0,
    last_error: "上次同步失败",
    last_synced_at: null,
  },
];

beforeEach(() => {
  window.history.replaceState({}, "", "/timeline/all");
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => {
    if (String(input).endsWith("/health")) {
      return new Response(JSON.stringify({
        status: "ok",
        workers: { general: { running: true, last_error: null } },
      }), { status: 200 });
    }
    if (String(input).endsWith("/sources")) {
      return new Response(JSON.stringify(sources), { status: 200 });
    }
    if (String(input).endsWith("/setup")) {
      return new Response(JSON.stringify(setupStatus), { status: 200 });
    }
    if (String(input).endsWith("/jobs/summary")) {
      return new Response(JSON.stringify({
        running: 0,
        queued: 0,
        active: 0,
        succeeded: 0,
        failed: 0,
        cancelled: 0,
        total: 0,
        completed: 0,
        progress_percent: 0,
        wave_total: 0,
        wave_completed: 0,
        wave_succeeded: 0,
        wave_failed: 0,
        wave_active: 0,
        wave_progress_percent: 0,
        active_batches: 0,
        stages: [],
        active_jobs: [],
      }), { status: 200 });
    }
    if (String(input).endsWith("/contents/content-1/read")) {
      return new Response(JSON.stringify({ id: "content-1", read_at: "2026-11-26T03:00:00Z" }), { status: 200 });
    }
    if (String(input).endsWith("/contents/content-1")) {
      return new Response(JSON.stringify({
        id: "content-1", source_id: "source-1", source_name: "宏观观察站", platform: "youtube",
        title: "测试内容", content_type: "video", published_at: "2026-11-26T01:30:00Z",
        published_at_estimated: false, canonical_url: "https://example.test/video", availability: "available",
        availability_reason: null, summary: null, viewpoints: [], unread: true,
        added_at: "2026-11-26T02:00:00Z", read_at: null, body_text: null, paragraphs: [], language: "zh",
        duration_ms: null, transcript: null, analysis: null,
      }), { status: 200 });
    }
    if (String(input).includes("/briefs/")) {
      return new Response(JSON.stringify({
        id: null, brief_date: "2026-11-26", status: "ready", summary: "", highlights: [],
        content_ids: [], content_count: 0, interpretation_count: 0, prediction_count: 0,
        is_stale: false, generated_at: null,
      }), { status: 200 });
    }
    return new Response(JSON.stringify({ items: [], next_cursor: null }), { status: 200 });
  }));
});

describe("workspace routes", () => {
  it("exposes API documentation and real service health in the header", async () => {
    render(<App />);

    expect(await screen.findByRole("button", { name: "服务正常，点击重新检查" })).toBeInTheDocument();
    const docs = screen.getByRole("link", { name: "API 文档（在新窗口打开）" });
    expect(docs).toHaveAttribute("href", "/docs");
    expect(docs).toHaveAttribute("target", "_blank");
  });

  it("opens the runtime settings panel from the workspace header", async () => {
    const user = userEvent.setup();
    render(<App />);

    await user.click(await screen.findByRole("button", { name: "设置 / 运行环境" }));

    expect(await screen.findByRole("dialog", { name: "运行环境" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /运行环境与诊断/ }));
    expect(screen.getByRole("region", { name: "网络 ASR" })).toHaveTextContent("Systran/faster-whisper-large-v3");
    await user.click(screen.getByRole("button", { name: "关闭运行环境" }));
    expect(screen.queryByRole("dialog", { name: "运行环境" })).not.toBeInTheDocument();
  });

  it("builds all, source and content routes without ambiguous identifiers", () => {
    expect(workspacePath()).toBe("/timeline/all");
    expect(workspacePath("source-1")).toBe("/timeline/sources/source-1");
    expect(workspacePath("source-1", "content/a b")).toBe(
      "/timeline/sources/source-1/content/content%2Fa%20b",
    );
    expect(workspacePath(undefined, "content-1")).toBe("/timeline/all/content/content-1");
  });

  it("switches from all updates to a blogger timeline", async () => {
    const user = userEvent.setup();
    render(<App />);

    await user.click(await screen.findByRole("button", { name: "宏观观察站" }));

    expect(await screen.findByTestId("blogger-timeline")).toBeInTheDocument();
    expect(window.location.pathname).toBe("/timeline/sources/source-1");
    expect(screen.getByRole("complementary", { name: "观点详情" })).toBeInTheDocument();
    expect(screen.getByText("上次同步失败")).toBeVisible();
    expect(screen.queryByTestId("all-updates")).not.toBeInTheDocument();
  });

  it("keeps the detail role when opening a content route", async () => {
    window.history.replaceState({}, "", "/timeline/all/content/content-1");
    render(<App />);

    expect(await screen.findByTestId("all-updates")).toBeInTheDocument();
    expect(screen.getByRole("complementary", { name: "观点详情" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "全部更新" })).toHaveAttribute("aria-pressed", "true");
  });
});
