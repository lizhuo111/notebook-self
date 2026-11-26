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
});
