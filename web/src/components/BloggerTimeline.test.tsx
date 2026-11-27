import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { apiClient } from "../api/client";
import { content, source, viewpoint } from "../test/fixtures";
import { BloggerTimeline } from "./BloggerTimeline";

describe("BloggerTimeline", () => {
  it("shows the exact prior comparison and a no-baseline state", async () => {
    const user = userEvent.setup();
    vi.spyOn(apiClient, "getComparison")
      .mockResolvedValueOnce({
        current: viewpoint,
        previous: { ...viewpoint, id: "viewpoint-old", statement: "维持中性观察" },
      })
      .mockResolvedValueOnce(null);
    const onSelect = vi.fn();
    render(<BloggerTimeline
      source={source}
      items={[content, { ...content, id: "content-2", title: "财政发力节奏", viewpoints: [{ ...viewpoint, id: "viewpoint-2", content_id: "content-2" }] }]}
      loading={false} loadingMore={false} error={null} nextCursor={null}
      selectedId={undefined} onSelect={onSelect} onLoadMore={vi.fn()}
    />);

    expect(await screen.findByText("维持中性观察")).toBeInTheDocument();
    expect(screen.getByText("资金环境改善仍需满足持续性条件")).toBeInTheDocument();
    expect(await screen.findByText("无可比观点")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "宏观观察站" })).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "查看前后观点" }));
    expect(onSelect).toHaveBeenCalledWith("content-1", "viewpoint-1");
  });

  it("compares every prediction on an entry and surfaces both periods' evidence and prior link", async () => {
    const user = userEvent.setup();
    const secondPrediction = { ...viewpoint, id: "viewpoint-2", topic_key: "财政", topic_label: "财政政策", statement: "财政力度温和扩张" };
    vi.spyOn(apiClient, "getComparison")
      .mockResolvedValueOnce({
        current: viewpoint,
        previous: {
          ...viewpoint,
          id: "viewpoint-prev-1",
          content_id: "content-prev",
          statement: "此前预期偏紧",
          evidence: [{ ...viewpoint.evidence[0], id: "ev-prev", quote: "上期原话摘录" }],
        },
      })
      .mockResolvedValueOnce(null);
    const onSelect = vi.fn();
    render(<BloggerTimeline
      source={source}
      items={[{ ...content, viewpoints: [viewpoint, secondPrediction] }]}
      loading={false} loadingMore={false} error={null} nextCursor={null}
      selectedId={undefined} onSelect={onSelect} onLoadMore={vi.fn()}
    />);

    expect(await screen.findByText(/前期证据：上期原话摘录/)).toBeInTheDocument();
    expect(screen.getByText(/本期证据：真正要看的是后续能否连续/)).toBeInTheDocument();
    expect(await screen.findByText("财政政策")).toBeInTheDocument();
    expect(screen.getByText("无可比观点")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "查看前期内容" }));
    expect(onSelect).toHaveBeenCalledWith("content-prev", "viewpoint-prev-1");
  });
});
