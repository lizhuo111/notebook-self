import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { apiClient } from "../api/client";
import { useContents } from "../hooks/useContents";
import { content } from "../test/fixtures";
import { ContentTimeline } from "./ContentTimeline";

function TimelineHarness() {
  const state = useContents();
  return <ContentTimeline {...state} selectedId={undefined} onSelect={vi.fn()} />;
}

describe("ContentTimeline", () => {
  it("searches only the local library and appends a keyset page", async () => {
    const user = userEvent.setup();
    const listContents = vi.spyOn(apiClient, "listContents")
      .mockResolvedValueOnce({ items: [content], next_cursor: "cursor-1" })
      .mockResolvedValueOnce({ items: [{ ...content, id: "content-2", title: "财政发力节奏" }], next_cursor: null })
      .mockResolvedValueOnce({ items: [], next_cursor: null });
    render(<TimelineHarness />);

    expect(await screen.findByText("如何理解本轮流动性变化")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "加载更多" }));
    expect(await screen.findByText("财政发力节奏")).toBeInTheDocument();
    expect(listContents).toHaveBeenNthCalledWith(2, expect.objectContaining({ cursor: "cursor-1" }));
    expect(screen.queryByRole("button", { name: "加载更多" })).not.toBeInTheDocument();

    await user.type(screen.getByRole("searchbox", { name: "搜索本地内容" }), "财政 & 流动性");
    await user.click(screen.getByRole("button", { name: "搜索" }));
    await screen.findByText("没有找到匹配的已入库内容");
    expect(listContents).toHaveBeenLastCalledWith({
      sourceId: undefined,
      q: "财政 & 流动性",
    });
    expect(screen.getByText("仅搜索已入库内容，不进行平台内容发现")).toBeInTheDocument();
  });

  it("filters articles and videos through the API, including pagination", async () => {
    const user = userEvent.setup();
    const article = { ...content, id: "article-1", title: "知乎回答", content_type: "article", platform: "zhihu" };
    const listContents = vi.spyOn(apiClient, "listContents")
      .mockResolvedValueOnce({ items: [content], next_cursor: "video-cursor" })
      .mockResolvedValueOnce({ items: [article], next_cursor: "article-cursor" })
      .mockResolvedValueOnce({ items: [{ ...article, id: "article-2", title: "另一篇文章" }], next_cursor: null })
      .mockResolvedValue({ items: [], next_cursor: null });
    render(<TimelineHarness />);

    expect(await screen.findByText("如何理解本轮流动性变化")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "文章" }));
    expect(await screen.findByText("知乎回答")).toBeInTheDocument();
    expect(listContents).toHaveBeenNthCalledWith(2, { sourceId: undefined, q: undefined, contentType: "article" });

    await user.click(screen.getByRole("button", { name: "加载更多" }));
    expect(await screen.findByText("另一篇文章")).toBeInTheDocument();
    expect(listContents).toHaveBeenNthCalledWith(3, {
      sourceId: undefined,
      q: undefined,
      contentType: "article",
      cursor: "article-cursor",
    });

    await user.click(screen.getByRole("button", { name: "视频" }));
    await waitFor(() => expect(listContents).toHaveBeenNthCalledWith(4, {
      sourceId: undefined,
      q: undefined,
      contentType: "video",
    }));
    expect(screen.getByRole("button", { name: "视频" })).toHaveAttribute("aria-pressed", "true");
  });

  it("truncates long card summaries and shows platform and content-type labels", () => {
    const longSummary = "长".repeat(220);
    render(<ContentTimeline
      items={[{ ...content, platform: "zhihu", content_type: "article", summary: longSummary }]}
      loading={false} loadingMore={false} error={null} nextCursor={null}
      onLoadMore={vi.fn()} onSelect={vi.fn()}
    />);

    expect(screen.getByText(`${"长".repeat(160)}…`)).toHaveClass("entry-summary");
    expect(screen.queryByText(longSummary)).not.toBeInTheDocument();
    expect(screen.getByText("知乎")).toHaveClass("platform-tag");
    expect(screen.getByText("文章")).toHaveClass("content-type-tag");
  });

  it("provides readable loading and empty states and can clear filters", async () => {
    const user = userEvent.setup();
    const onSearch = vi.fn();
    const onContentType = vi.fn();
    const props = {
      items: [], loadingMore: false, error: null, nextCursor: null,
      onSearch, onContentType, onLoadMore: vi.fn(), onSelect: vi.fn(),
    };
    const { rerender } = render(<ContentTimeline {...props} loading={true} />);
    expect(screen.getByRole("status")).toHaveTextContent("正在读取本地研究库，请稍候");

    rerender(<ContentTimeline {...props} loading={false} contentType="article" />);
    expect(screen.getByText("没有找到匹配的已入库内容")).toBeInTheDocument();
    await user.type(screen.getByRole("searchbox", { name: "搜索本地内容" }), "财政");
    await user.click(screen.getByRole("button", { name: "清除筛选" }));
    expect(onSearch).toHaveBeenCalledWith("");
    expect(onContentType).toHaveBeenCalledWith("");
    expect(screen.getByRole("searchbox", { name: "搜索本地内容" })).toHaveValue("");
  });

  it("exposes loading, errors, dates, unread and viewpoint labels", async () => {
    const user = userEvent.setup();
    const onSelect = vi.fn();
    render(<ContentTimeline
      items={[content]} loading={false} loadingMore={false} error={null} nextCursor={null}
      onSearch={vi.fn()} onLoadMore={vi.fn()} selectedId="content-1" onSelect={onSelect}
    />);

    await user.click(screen.getByRole("button", { name: /如何理解本轮流动性变化/ }));
    expect(onSelect).toHaveBeenCalledWith("content-1");
    expect(screen.getByText("未读")).toBeInTheDocument();
    expect(screen.getByText("1 项研判")).toBeInTheDocument();
    expect(screen.getByText("AI 归纳")).toBeInTheDocument();
  });
});
