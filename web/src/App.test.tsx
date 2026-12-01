import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import App from "./App";
import { bloggersPath, topicsPath } from "./routes";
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
];

const researchTopics = [
  {
    id: "topic-1",
    name: "A股流动性",
    description: "两融与央行",
    sort_order: 0,
    video_count: 1,
    viewpoint_count: 2,
    backfill_running: false,
    synthesis_generated_at: null,
    created_at: "2026-11-30T00:00:00Z",
    updated_at: "2026-11-30T00:00:00Z",
  },
];

let fetchSpy: ReturnType<typeof vi.fn>;

beforeEach(() => {
  window.history.replaceState({}, "", "/");
  fetchSpy = vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input);
    if (url.endsWith("/health")) {
      return new Response(JSON.stringify({
        status: "ok",
        workers: { general: { running: true, last_error: null } },
      }), { status: 200 });
    }
    if (url.endsWith("/sources")) {
      return new Response(JSON.stringify(sources), { status: 200 });
    }
    if (url.endsWith("/setup")) {
      return new Response(JSON.stringify(setupStatus), { status: 200 });
    }
    if (url.endsWith("/jobs/summary")) {
      return new Response(JSON.stringify({
        running: 0, queued: 0, active: 0, succeeded: 0, failed: 0, cancelled: 0,
        total: 0, completed: 0, progress_percent: 0, wave_total: 0, wave_completed: 0,
        wave_succeeded: 0, wave_failed: 0, wave_active: 0, wave_progress_percent: 0,
        active_batches: 0, stages: [], active_jobs: [], tasks: [],
      }), { status: 200 });
    }
    if (url.endsWith("/research-topics")) {
      return new Response(JSON.stringify(researchTopics), { status: 200 });
    }
    if (url.includes("/research-topics/topic-1/timeline")) {
      return new Response(JSON.stringify({
        topic: researchTopics[0],
        items: [],
        next_cursor: null,
        available_months: [],
        available_sources: [],
        synthesis: null,
      }), { status: 200 });
    }
    if (url.includes("/pool/videos")) {
      return new Response(JSON.stringify({
        items: [],
        next_cursor: null,
        total_count: 0,
        unassigned_count: 0,
      }), { status: 200 });
    }
    if (url.includes("/briefs/")) {
      throw new Error("Frontend must never call /briefs/ endpoints");
    }
    return new Response(JSON.stringify({ items: [], next_cursor: null }), { status: 200 });
  });
  vi.stubGlobal("fetch", fetchSpy);
});

describe("dual-workspace routes and shell", () => {
  it("lands on 议题研究 with no DailyBrief, no /briefs/ calls, and clean topbar", async () => {
    render(<App />);

    expect(await screen.findByTestId("topic-timeline")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "服务正常，点击重新检查" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /API 文档/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "添加来源" })).not.toBeInTheDocument();
    expect(screen.queryByLabelText("今日简报")).not.toBeInTheDocument();
    expect(fetchSpy.mock.calls.some(([url]) => String(url).includes("/briefs/"))).toBe(false);
  });

  it("switches cleanly between 议题研究 and 博主池 standalone page", async () => {
    const user = userEvent.setup();
    render(<App />);

    expect(await screen.findByTestId("topic-timeline")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /博主池/ }));

    expect(await screen.findByTestId("blogger-pool")).toBeInTheDocument();
    expect(window.location.pathname).toContain("/bloggers");
    expect(screen.getByRole("button", { name: "宏观观察站" })).toBeInTheDocument();
  });

  it("redirects legacy /timeline/all to /topics and builds clean route helpers", async () => {
    expect(topicsPath()).toBe("/topics");
    expect(topicsPath("pool")).toBe("/topics/pool");
    expect(topicsPath("t-1", "c-1")).toBe("/topics/t-1?content=c-1");
    expect(bloggersPath("s-1", "c-1")).toBe("/bloggers/s-1?content=c-1");

    window.history.replaceState({}, "", "/timeline/all");
    render(<App />);
    await waitFor(() => {
      expect(window.location.pathname).toMatch(/^\/topics/);
    });
  });

  it("opens runtime settings from the workspace header", async () => {
    const user = userEvent.setup();
    render(<App />);

    await user.click(await screen.findByRole("button", { name: "设置 / 运行环境" }));
    expect(await screen.findByRole("dialog", { name: "运行环境" })).toBeInTheDocument();
  });
});
