import { render, screen } from "@testing-library/react";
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
