import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { apiClient } from "../api/client";
import { source } from "../test/fixtures";
import { HistoryRangeDialog } from "./HistoryRangeDialog";

describe("HistoryRangeDialog", () => {
  it("previews videos in a date range, preselects unanalyzed items, and queues a history batch", async () => {
    const user = userEvent.setup();
    const preview = vi.spyOn(apiClient, "previewSourceHistory").mockResolvedValue({
      source_id: source.source_id,
      start_date: "2026-10-01",
      end_date: "2026-10-31",
      total_duration_ms: 420_000,
      items: [
        {
          external_id: "v1",
          canonical_url: "https://example.test/v1",
          title: "十月政策解读",
          published_at: "2026-10-12T04:00:00Z",
          duration_ms: 180_000,
          content_type: "video",
          availability: "available",
          already_in_library: false,
          already_analyzed: false,
        },
        {
          external_id: "v2",
          canonical_url: "https://example.test/v2",
          title: "已分析历史视频",
          published_at: "2026-10-05T04:00:00Z",
          duration_ms: 240_000,
          content_type: "video",
          availability: "available",
          already_in_library: true,
          already_analyzed: true,
        },
      ],
    });
    const analyze = vi.spyOn(apiClient, "analyzeSourceHistory").mockResolvedValue({
      batch_id: "batch-range-1",
      queued_count: 1,
      skipped_count: 0,
    });
    const onQueued = vi.fn();

    render(<HistoryRangeDialog source={source} onClose={vi.fn()} onQueued={onQueued} onShowJobs={vi.fn()} />);

    await user.click(screen.getByRole("button", { name: "扫描该时段视频" }));

    expect(preview).toHaveBeenCalledOnce();
    expect(await screen.findByText("十月政策解读")).toBeInTheDocument();
    expect(screen.getByText("已分析历史视频")).toBeInTheDocument();
    const checkboxes = screen.getAllByRole("checkbox");
    expect(checkboxes[0]).toBeChecked();
    expect(checkboxes[1]).not.toBeChecked();

    await user.click(screen.getByRole("button", { name: "开始分析所选（1 条）" }));

    expect(analyze).toHaveBeenCalledWith(source.source_id, "2026-10-01", "2026-10-31", ["https://example.test/v1"]);
    expect(await screen.findByRole("status")).toHaveTextContent("共排队 1 条内容");
    expect(onQueued).toHaveBeenCalledOnce();
  });
});
