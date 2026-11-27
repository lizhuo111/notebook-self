import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { apiClient } from "../api/client";
import { viewpoint } from "../test/fixtures";
import { TopicExplorer } from "./TopicExplorer";

describe("TopicExplorer", () => {
  it("lists topics, filters cross-blogger viewpoints by topic and type, and opens cited detail", async () => {
    const user = userEvent.setup();
    vi.spyOn(apiClient, "listTopics").mockResolvedValue([
      {
        topic_key: "流动性",
        topic_label: "流动性",
        viewpoint_count: 2,
        interpretation_count: 0,
        prediction_count: 2,
        source_count: 2,
        latest_published_at: "2026-11-26T01:30:00Z",
      },
    ]);
    const listViewpoints = vi.spyOn(apiClient, "listViewpoints").mockResolvedValue([
      {
        ...viewpoint,
        source_id: "source-1",
        source_name: "宏观观察站",
        platform: "youtube",
        content_title: "如何理解本轮流动性变化",
        published_at: "2026-11-26T01:30:00Z",
        canonical_url: "https://example.test/video",
      },
    ]);
    const onSelect = vi.fn();

    render(<TopicExplorer onSelect={onSelect} />);

    expect(await screen.findByText("资金环境改善仍需满足持续性条件")).toBeInTheDocument();
    const topicGroup = screen.getByRole("group", { name: "按主题筛选" });
    await user.click(within(topicGroup).getByRole("button", { name: /流动性/ }));
    expect(listViewpoints).toHaveBeenLastCalledWith(expect.objectContaining({ topicKey: "流动性" }));

    await user.click(screen.getByRole("button", { name: "未来研判" }));
    expect(listViewpoints).toHaveBeenLastCalledWith(expect.objectContaining({ topicKey: "流动性", type: "prediction" }));

    await user.click(screen.getByRole("button", { name: /资金环境改善仍需满足持续性条件/ }));
    expect(onSelect).toHaveBeenCalledWith("content-1", "viewpoint-1");
  });
});
