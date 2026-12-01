import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import type { Content, ResearchTopic, Source } from "../api/types";
import { BloggerPoolView } from "./BloggerPoolView";

const source: Source = {
  source_id: "s-1",
  subscription_id: "sub-1",
  platform: "bilibili",
  name: "斯温实验室",
  alias: null,
  group_name: "宏观与A股",
  enabled: true,
  canonical_url: "https://space.bilibili.com/1",
  unread_count: 1,
  last_error: null,
  last_synced_at: null,
  subscribed: true,
  syncable: true,
};

const topics: ResearchTopic[] = [
  {
    id: "t-1",
    name: "A股流动性",
    description: "",
    sort_order: 0,
    video_count: 1,
    viewpoint_count: 2,
    backfill_running: false,
    synthesis_generated_at: null,
    created_at: "2026-11-30T00:00:00Z",
    updated_at: "2026-11-30T00:00:00Z",
  },
];

const items: Content[] = [
  {
    id: "c-ready",
    source_id: "s-1",
    source_name: "斯温实验室",
    platform: "bilibili",
    title: "融资保证金降到80%",
    content_type: "video",
    published_at: "2026-11-30T03:00:00Z",
    published_at_estimated: false,
    canonical_url: "https://bilibili.com/video/BV1",
    availability: "available",
    availability_reason: null,
    summary: "完整摘要",
    core_takeaway: "保证金降至80%，理论打开4000亿增量空间",
    topic_ids: ["t-1"],
    active_job_stage: null,
    active_job_progress: null,
    viewpoints: [],
    unread: true,
    added_at: "2026-11-30T03:00:00Z",
    read_at: null,
  },
  {
    id: "c-processing",
    source_id: "s-1",
    source_name: "斯温实验室",
    platform: "bilibili",
    title: "花旗2027中国房地产展望",
    content_type: "video",
    published_at: "2026-11-26T08:00:00Z",
    published_at_estimated: false,
    canonical_url: "https://bilibili.com/video/BV2",
    availability: "available",
    availability_reason: null,
    summary: null,
    core_takeaway: null,
    topic_ids: [],
    active_job_stage: "正在转录",
    active_job_progress: 64,
    viewpoints: [],
    unread: false,
    added_at: "2026-11-26T08:00:00Z",
    read_at: "2026-11-26T09:00:00Z",
  },
];

describe("BloggerPoolView", () => {
  it("renders compact video cards with core_takeaway, live progress, topic tags, and history trigger", async () => {
    const user = userEvent.setup();
    const fetchSpy = vi.spyOn(globalThis, "fetch");
    const onSelect = vi.fn();
    const onAssignContent = vi.fn();
    const onOpenHistoryRange = vi.fn();

    render(
      <BloggerPoolView
        source={source}
        items={items}
        topics={topics}
        loading={false}
        loadingMore={false}
        error={null}
        nextCursor={null}
        onSelect={onSelect}
        onAssignContent={onAssignContent}
        onOpenHistoryRange={onOpenHistoryRange}
        onLoadMore={vi.fn()}
      />,
    );

    expect(screen.getByText("融资保证金降到80%")).toBeInTheDocument();
    expect(screen.getByText(/保证金降至80%，理论打开4000亿增量空间/)).toBeInTheDocument();
    expect(screen.getByText("A股流动性")).toBeInTheDocument();
    expect(screen.getByText(/正在转录 64%/)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "按时间选段分析历史" }));
    expect(onOpenHistoryRange).toHaveBeenCalledTimes(1);

    await user.click(screen.getByRole("button", { name: "+ 归入" }));
    expect(onAssignContent).toHaveBeenCalledWith(items[0]);

    await user.click(screen.getByText("融资保证金降到80%"));
    expect(onSelect).toHaveBeenCalledWith("c-ready");

    // Must not trigger legacy per-prediction /comparison fetches
    expect(fetchSpy).not.toHaveBeenCalled();
  });
});
