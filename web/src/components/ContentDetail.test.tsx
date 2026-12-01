import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { apiClient } from "../api/client";
import type { ContentDetail as ContentDetailData } from "../api/types";
import { content, viewpoint } from "../test/fixtures";
import { ContentDetail } from "./ContentDetail";

vi.mock("../api/client", () => ({
  apiClient: {
    getContent: vi.fn(),
    markRead: vi.fn(),
    deleteContent: vi.fn(),
    reanalyzeContent: vi.fn(),
  },
}));

const detail: ContentDetailData = {
  ...content,
  body_text: "第一段正文\n第二段正文",
  paragraphs: ["第一段正文", "第二段正文"],
  language: "zh",
  duration_ms: 300000,
  transcript: {
    id: "transcript-1",
    text: "第一段转写。真正要看的是后续能否连续。",
    provider: "local",
    model: "test-model",
    language: "zh",
    segments: [
      { id: "segment-0", index: 0, start_ms: 0, end_ms: 100000, text: "第一段转写。" },
      { id: "segment-1", index: 1, start_ms: 134000, end_ms: 188000, text: "真正要看的是后续能否连续。" },
    ],
  },
  analysis: {
    id: "analysis-1",
    summary: "归纳 <img src=x onerror=alert(1)>，不应执行。",
    provider: "test",
    model: "test-model",
    prompt_version: "v1",
    schema_version: "v1",
    input_hash: "hash",
    updated_at: "2026-11-26T02:00:00Z",
  },
};

describe("ContentDetail", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(apiClient.getContent).mockResolvedValue(detail);
    vi.mocked(apiClient.markRead).mockResolvedValue({ id: detail.id, read_at: "2026-11-26T03:00:00Z" });
    Element.prototype.scrollIntoView = vi.fn();
  });

  it("marks only the opened content as read, locates transcript evidence and renders HTML as text", async () => {
    const user = userEvent.setup();
    const onRead = vi.fn();
    render(<ContentDetail contentId={detail.id} selectedViewpointId={viewpoint.id} onRead={onRead} />);

    expect(await screen.findByRole("heading", { name: detail.title })).toBeInTheDocument();
    expect(apiClient.getContent).toHaveBeenCalledWith(detail.id);
    expect(apiClient.markRead).toHaveBeenCalledWith(detail.id);
    await waitFor(() => expect(onRead).toHaveBeenCalledTimes(1));
    expect(screen.getByText("AI 归纳，需核实")).toBeInTheDocument();
    expect(screen.getByText(/资金利率持续回落/)).toBeInTheDocument();
    expect(screen.getByText(/传导节奏仍不确定/)).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "观点", selected: true })).toBeInTheDocument();

    await user.click(screen.getByRole("tab", { name: "原文摘要" }));
    expect(screen.getByText("归纳 <img src=x onerror=alert(1)>，不应执行。")).toBeInTheDocument();
    expect(document.querySelector("img")).toBeNull();

    await user.click(screen.getByRole("tab", { name: "观点" }));
    await user.click(screen.getByRole("button", { name: "查看原文位置" }));
    expect(screen.getByRole("tab", { name: "正文／转写", selected: true })).toBeInTheDocument();
    const segment = document.getElementById("transcript-segment-segment-1");
    expect(segment).toHaveAttribute("data-evidence-active", "true");
    await waitFor(() => expect(segment?.scrollIntoView).toHaveBeenCalled());
    expect(screen.getByRole("link", { name: "从 02:14 打开原视频" })).toHaveAttribute("href", "https://example.test/video?t=134");
    expect(screen.getByRole("link", { name: "打开原始内容" })).toHaveAttribute("href", detail.canonical_url);
  });

  it("requires overwrite confirmation before scheduling reanalysis", async () => {
    const user = userEvent.setup();
    const onJobCreated = vi.fn();
    vi.mocked(apiClient.reanalyzeContent).mockResolvedValue({ id: "job-reanalysis", kind: "analyze", status: "queued" });
    render(<ContentDetail contentId={detail.id} onJobCreated={onJobCreated} />);
    await screen.findByRole("heading", { name: detail.title });

    await user.click(screen.getByRole("button", { name: "重新分析" }));
    expect(screen.getByText(/覆盖当前版本/)).toBeInTheDocument();
    expect(screen.getByText(/手动议题归属/)).toBeInTheDocument();
    expect(apiClient.reanalyzeContent).not.toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: "确认覆盖并重新分析" }));

    await waitFor(() => expect(apiClient.reanalyzeContent).toHaveBeenCalledWith(detail.id, true));
    expect(onJobCreated).toHaveBeenCalledWith("job-reanalysis");
    expect(screen.getByText(/已加入后台分析任务/)).toBeInTheDocument();
  });

  it("offers a retry when detail loading fails", async () => {
    const user = userEvent.setup();
    vi.mocked(apiClient.getContent)
      .mockRejectedValueOnce(new Error("详情暂时无法读取"))
      .mockResolvedValueOnce(detail);
    render(<ContentDetail contentId={detail.id} />);
    expect(await screen.findByRole("alert")).toHaveTextContent("详情暂时无法读取");
    await user.click(screen.getByRole("button", { name: "重新加载详情" }));
    expect(await screen.findByRole("heading", { name: detail.title })).toBeInTheDocument();
    expect(apiClient.markRead).toHaveBeenCalledTimes(1);
  });

  it("partitions viewpoints into current topic first and exposes per-viewpoint topic assignment", async () => {
    const user = userEvent.setup();
    const otherVp = {
      ...viewpoint,
      id: "vp-other",
      topic_label: "其他议题观点",
      statement: "这是属于其他议题的论点",
      topic_ids: [],
    };
    const inTopicVp = {
      ...viewpoint,
      id: "vp-in-topic",
      topic_label: "当前议题观点",
      statement: "这是属于当前议题的论点",
      topic_ids: ["topic-1"],
    };
    vi.mocked(apiClient.getContent).mockResolvedValue({
      ...detail,
      viewpoints: [otherVp, inTopicVp],
    });
    const onAssignVp = vi.fn();

    render(
      <ContentDetail
        contentId={detail.id}
        contextTopicId="topic-1"
        contextTopicName="A股流动性"
        onAssignViewpointTopic={onAssignVp}
      />,
    );

    expect(await screen.findByText(/本议题「A股流动性」相关论点/)).toBeInTheDocument();
    expect(screen.getByText(/本期视频其他论点/)).toBeInTheDocument();

    const cards = screen.getAllByRole("article");
    expect(cards[0]).toHaveTextContent("这是属于当前议题的论点");
    expect(cards[1]).toHaveTextContent("这是属于其他议题的论点");

    await user.click(screen.getAllByRole("button", { name: /议题/ })[0]);
    expect(onAssignVp).toHaveBeenCalledWith(inTopicVp);
  });

  it("offers paragraph evidence for a legacy article transcript without segments", async () => {
    const user = userEvent.setup();
    vi.mocked(apiClient.getContent).mockResolvedValue({
      ...detail,
      content_type: "article",
      transcript: { ...detail.transcript!, segments: [] },
    });
    render(<ContentDetail contentId={detail.id} />);
    await screen.findByRole("heading", { name: detail.title });

    await user.click(screen.getByRole("button", { name: "编辑观点" }));

    expect(screen.getByLabelText("证据位置 1")).toBeInTheDocument();
    expect(screen.getByRole("option", { name: "第 2 段" })).toBeInTheDocument();
  });

  it("skips markRead when the opened content is already read", async () => {
    const onRead = vi.fn();
    vi.mocked(apiClient.getContent).mockResolvedValue({ ...detail, unread: false, read_at: "2026-11-26T02:30:00Z" });
    render(<ContentDetail contentId={detail.id} onRead={onRead} />);

    expect(await screen.findByRole("heading", { name: detail.title })).toBeInTheDocument();
    expect(apiClient.markRead).not.toHaveBeenCalled();
    expect(onRead).not.toHaveBeenCalled();
  });

  it("clears the previous content when switching to another content that fails to load", async () => {
    vi.mocked(apiClient.getContent)
      .mockResolvedValueOnce(detail)
      .mockRejectedValueOnce(new Error("目标内容不存在"));
    const { rerender } = render(<ContentDetail contentId={detail.id} />);
    expect(await screen.findByRole("heading", { name: detail.title })).toBeInTheDocument();

    rerender(<ContentDetail contentId="content-missing" />);

    expect(await screen.findByRole("alert")).toHaveTextContent("目标内容不存在");
    expect(screen.queryByRole("heading", { name: detail.title })).not.toBeInTheDocument();
  });

  it("deletes the content after confirmation and notifies parent", async () => {
    const user = userEvent.setup();
    const onDeleted = vi.fn();
    vi.mocked(apiClient.deleteContent).mockResolvedValue({
      id: detail.id,
      source_id: detail.source_id,
      deleted: true,
      was_unread: false,
    });
    render(<ContentDetail contentId={detail.id} onDeleted={onDeleted} />);
    await screen.findByRole("heading", { name: detail.title });

    await user.click(screen.getByRole("button", { name: "删除条目" }));
    expect(screen.getByRole("alertdialog", { name: "确认删除条目" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "确认删除条目" }));

    await waitFor(() => expect(apiClient.deleteContent).toHaveBeenCalledWith(detail.id));
    expect(onDeleted).toHaveBeenCalledWith(detail.id, detail.source_id, false);
  });
});
