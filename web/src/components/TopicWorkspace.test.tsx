import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { apiClient } from "../api/client";
import type { PoolVideoPage, ResearchTopic, TopicSynthesis, TopicTimelineResponse } from "../api/types";
import { ResearchTopicRail } from "./ResearchTopicRail";
import { AssignTopicDialog, CreateEditTopicDialog } from "./TopicDialogs";
import { TopicTimelineView } from "./TopicTimelineView";
import { ViewpointPoolView } from "./ViewpointPoolView";

const sampleTopic: ResearchTopic = {
  id: "topic-1",
  name: "A股流动性与稳市政策",
  description: "融资融券、央行流动性投放",
  sort_order: 0,
  video_count: 2,
  viewpoint_count: 4,
  backfill_running: false,
  synthesis_generated_at: null,
  created_at: "2026-11-30T00:00:00Z",
  updated_at: "2026-11-30T00:00:00Z",
};

const sampleTimeline: TopicTimelineResponse = {
  topic: sampleTopic,
  items: [
    {
      content_id: "c-1",
      source_id: "s-1",
      source_name: "斯温实验室",
      platform: "bilibili",
      title: "融资保证金降到80%",
      published_at: "2026-11-30T03:00:00Z",
      headline: "保证金降至80%，理论打开4000亿增量空间",
      has_prediction: true,
      viewpoint_count: 3,
      primary_viewpoint_id: "vp-1",
      topic_viewpoint_ids: ["vp-1", "vp-2", "vp-3"],
      all_viewpoint_count: 3,
      other_topic_ids: [],
    },
    {
      content_id: "c-2",
      source_id: "s-2",
      source_name: "尖峰苏打cfz",
      platform: "bilibili",
      title: "十月流动性观察",
      published_at: "2026-10-20T03:00:00Z",
      headline: "十月成交放量反映风险偏好回升",
      has_prediction: false,
      viewpoint_count: 1,
      primary_viewpoint_id: "vp-4",
      topic_viewpoint_ids: ["vp-4"],
      all_viewpoint_count: 2,
      other_topic_ids: ["topic-2"],
    },
  ],
  next_cursor: null,
  available_months: ["2026-11", "2026-10"],
  available_sources: [
    { source_id: "s-1", source_name: "斯温实验室", platform: "bilibili", video_count: 1 },
    { source_id: "s-2", source_name: "尖峰苏打cfz", platform: "bilibili", video_count: 1 },
  ],
  synthesis: null,
};

describe("Topic workspace components", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("renders compact vertical timeline grouped by month and date with one node per video", async () => {
    const user = userEvent.setup();
    const getTimeline = vi.spyOn(apiClient, "getResearchTopicTimeline").mockResolvedValue(sampleTimeline);
    const synthResult: TopicSynthesis = {
      items: [{ label: "演变主线", text: "政策信号连续加码", viewpoint_ids: ["vp-1"] }],
      model: "test-model",
      provider: "fake",
      generated_at: "2026-12-01T00:00:00Z",
      is_stale: false,
    };
    const synthesize = vi.spyOn(apiClient, "synthesizeResearchTopic").mockResolvedValue(synthResult);
    const onSelectContent = vi.fn();

    render(
      <TopicTimelineView
        topicId="topic-1"
        selectedContentId={undefined}
        onSelectContent={onSelectContent}
        onOpenPool={vi.fn()}
      />,
    );

    expect(await screen.findByText("保证金降至80%，理论打开4000亿增量空间")).toBeInTheDocument();
    expect(screen.getByText("2026-11", { selector: ".tl-month-label" })).toBeInTheDocument();
    expect(screen.getByText("3 论点")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "按博主" }));
    expect(screen.getByText("斯温实验室", { selector: ".blogger-section-name" })).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "仅看含研判" }));
    await waitFor(() => {
      expect(getTimeline).toHaveBeenCalledWith("topic-1", expect.objectContaining({ onlyPredictions: true }));
    });

    await user.click(screen.getByRole("button", { name: /AI 梳理演变/ }));
    expect(await screen.findByText("政策信号连续加码")).toBeInTheDocument();
    expect(synthesize).toHaveBeenCalledWith("topic-1", false);

    await user.click(screen.getByText("保证金降至80%，理论打开4000亿增量空间"));
    expect(onSelectContent).toHaveBeenCalledWith("c-1", "vp-1");
  });

  it("creates and deletes research topics from the rail without dropping pool items", async () => {
    const user = userEvent.setup();
    const createMock = vi.spyOn(apiClient, "createResearchTopic").mockResolvedValue({
      topic: { ...sampleTopic, id: "topic-new", name: "AI短剧" },
      backfill_job_id: "job-1",
    });
    const onDelete = vi.fn();
    const onSaved = vi.fn();

    render(
      <>
        <ResearchTopicRail
          topics={[sampleTopic]}
          activeTopicId="topic-1"
          totalPoolVideos={5}
          unassignedPoolVideos={2}
          loading={false}
          error={null}
          onSelect={vi.fn()}
          onCreate={vi.fn()}
          onEdit={vi.fn()}
          onDelete={onDelete}
          onRetry={vi.fn()}
        />
        <CreateEditTopicDialog onClose={vi.fn()} onSaved={onSaved} />
      </>,
    );

    await user.click(screen.getByRole("button", { name: "删除议题 A股流动性与稳市政策" }));
    await user.click(screen.getByRole("button", { name: "确认删除议题" }));
    expect(onDelete).toHaveBeenCalledWith(sampleTopic);

    await user.type(screen.getByLabelText("议题名称"), "AI短剧");
    await user.type(screen.getByLabelText(/关键词/), "红果短剧、AI短剧");
    await user.click(screen.getByRole("button", { name: "创建并回扫历史" }));

    await waitFor(() => {
      expect(createMock).toHaveBeenCalledWith(expect.objectContaining({
        name: "AI短剧",
        description: "红果短剧、AI短剧",
        autoBackfill: true,
      }));
      expect(onSaved).toHaveBeenCalled();
    });
  });

  it("filters viewpoint pool by unassigned and opens assign dialog to link or seed new topic", async () => {
    const user = userEvent.setup();
    const poolPage: PoolVideoPage = {
      items: [
        {
          content_id: "c-drama",
          source_id: "s-2",
          source_name: "尖峰苏打cfz",
          platform: "bilibili",
          title: "红果与AI短剧",
          published_at: "2026-10-24T03:00:00Z",
          headline: "AI短剧内容质量持续抬升",
          has_prediction: true,
          viewpoint_count: 2,
          topics: [],
        },
      ],
      next_cursor: null,
      total_count: 3,
      unassigned_count: 1,
    };
    const listPool = vi.spyOn(apiClient, "listPoolVideos").mockResolvedValue(poolPage);
    const assignContent = vi.spyOn(apiClient, "assignContentTopic").mockResolvedValue({
      content_id: "c-drama",
      topic_id: "topic-1",
      assigned_viewpoints: 2,
    });
    const onCreateFromSeed = vi.fn();
    const onAssignClick = vi.fn();

    render(
      <>
        <ViewpointPoolView
          selectedContentId={undefined}
          onSelectContent={vi.fn()}
          onAssignContent={onAssignClick}
          onCreateTopic={vi.fn()}
        />
        <AssignTopicDialog
          mode="content"
          targetId="c-drama"
          targetTitle="红果与AI短剧"
          selectedTopicIds={[]}
          topics={[sampleTopic]}
          onClose={vi.fn()}
          onChanged={vi.fn()}
          onCreateFromSeed={onCreateFromSeed}
        />
      </>,
    );

    expect(await screen.findByText("AI短剧内容质量持续抬升")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /^未归议题/ }));
    await waitFor(() => {
      expect(listPool).toHaveBeenCalledWith(expect.objectContaining({ assignment: "unassigned" }));
    });

    await user.click(screen.getByLabelText("A股流动性与稳市政策"));
    await waitFor(() => {
      expect(assignContent).toHaveBeenCalledWith("c-drama", "topic-1");
    });

    await user.click(screen.getByRole("button", { name: /\+ 以此新建议题/ }));
    expect(onCreateFromSeed).toHaveBeenCalled();
  });

  it("loads additional pages via next_cursor in both TopicTimelineView and ViewpointPoolView", async () => {
    const user = userEvent.setup();
    const page1Timeline: TopicTimelineResponse = {
      ...sampleTimeline,
      items: [sampleTimeline.items[0]],
      next_cursor: "1",
    };
    const page2Timeline: TopicTimelineResponse = {
      ...sampleTimeline,
      items: [sampleTimeline.items[1]],
      next_cursor: null,
    };
    const getTimeline = vi.spyOn(apiClient, "getResearchTopicTimeline")
      .mockResolvedValueOnce(page1Timeline)
      .mockResolvedValueOnce(page2Timeline);

    const page1Pool: PoolVideoPage = {
      items: [
        {
          content_id: "c-1", source_id: "s-1", source_name: "斯温实验室", platform: "bilibili",
          title: "第一页视频", published_at: "2026-11-30T03:00:00Z", headline: "第一页主观点",
          has_prediction: false, viewpoint_count: 1, topics: [],
        },
      ],
      next_cursor: "1",
      total_count: 2,
      unassigned_count: 2,
    };
    const page2Pool: PoolVideoPage = {
      items: [
        {
          content_id: "c-2", source_id: "s-2", source_name: "尖峰苏打", platform: "bilibili",
          title: "第二页视频", published_at: "2026-10-20T03:00:00Z", headline: "第二页主观点",
          has_prediction: false, viewpoint_count: 1, topics: [],
        },
      ],
      next_cursor: null,
      total_count: 2,
      unassigned_count: 2,
    };
    const listPool = vi.spyOn(apiClient, "listPoolVideos")
      .mockResolvedValueOnce(page1Pool)
      .mockResolvedValueOnce(page2Pool);

    render(
      <>
        <TopicTimelineView topicId="topic-1" onSelectContent={vi.fn()} onOpenPool={vi.fn()} />
        <ViewpointPoolView onSelectContent={vi.fn()} onAssignContent={vi.fn()} onCreateTopic={vi.fn()} />
      </>,
    );

    expect(await screen.findByText("保证金降至80%，理论打开4000亿增量空间")).toBeInTheDocument();
    expect(await screen.findByText("第一页主观点")).toBeInTheDocument();

    const loadMoreButtons = screen.getAllByRole("button", { name: "加载更多" });
    expect(loadMoreButtons).toHaveLength(2);
    await user.click(loadMoreButtons[0]);
    await user.click(loadMoreButtons[1]);

    expect(await screen.findByText("十月成交放量反映风险偏好回升")).toBeInTheDocument();
    expect(await screen.findByText("第二页主观点")).toBeInTheDocument();
    expect(getTimeline).toHaveBeenCalledWith("topic-1", expect.objectContaining({ cursor: "1" }));
    expect(listPool).toHaveBeenCalledWith(expect.objectContaining({ cursor: "1" }));
  });
});
