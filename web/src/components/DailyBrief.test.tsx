import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { apiClient } from "../api/client";
import { useBrief } from "../hooks/useBrief";
import { brief, job } from "../test/fixtures";
import { DailyBrief } from "./DailyBrief";

function BriefConsumer() {
  const state = useBrief("2026-11-26");
  return <DailyBrief {...state} onSelect={vi.fn()} onRefresh={state.refresh} />;
}

describe("DailyBrief", () => {
  it("shows loading, missing and stale states without calculating counts in the browser", async () => {
    const user = userEvent.setup();
    const onRefresh = vi.fn();
    const { rerender } = render(
      <DailyBrief brief={null} loading={true} refreshing={false} error={null} onRefresh={onRefresh} onSelect={vi.fn()} />,
    );
    expect(screen.getByRole("status")).toHaveTextContent("正在读取简报");

    rerender(<DailyBrief brief={{ ...brief, status: "missing" }} loading={false} refreshing={false} error={null} onRefresh={onRefresh} onSelect={vi.fn()} />);
    await user.click(screen.getByRole("button", { name: "生成今日简报" }));
    expect(onRefresh).toHaveBeenCalledOnce();

    rerender(<DailyBrief brief={{ ...brief, status: "stale", is_stale: true, content_count: 999 }} loading={false} refreshing={false} error={null} onRefresh={onRefresh} onSelect={vi.fn()} />);
    expect(screen.getByText("内容或观点已更新，简报需要刷新。")).toBeInTheDocument();
    expect(screen.getByText("999 条新内容")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "刷新简报" })).toBeEnabled();
  });

  it("opens the exact cited content and viewpoint", async () => {
    const user = userEvent.setup();
    const onSelect = vi.fn();
    render(<DailyBrief brief={brief} loading={false} refreshing={false} error={null} onRefresh={vi.fn()} onSelect={onSelect} />);

    await user.click(screen.getByRole("button", { name: /资金环境改善仍需满足持续性条件/ }));

    expect(onSelect).toHaveBeenCalledWith("content-1", "viewpoint-1");
    expect(screen.getByText("AI 归纳 · 每项重点均可追溯")).toBeInTheDocument();
  });

  it("polls a queued refresh and reports failure without polling after unmount", async () => {
    vi.useFakeTimers();
    vi.spyOn(apiClient, "getBrief").mockResolvedValue({ ...brief, status: "missing" });
    vi.spyOn(apiClient, "refreshBrief").mockResolvedValue(job);
    const getJob = vi.spyOn(apiClient, "getJob").mockResolvedValue({
      ...job, status: "failed", last_error: "摘要服务失败",
    });
    const view = render(<BriefConsumer />);
    await act(async () => { await Promise.resolve(); });

    await act(async () => { await vi.advanceTimersByTimeAsync(500); });

    expect(screen.getByRole("alert")).toHaveTextContent("摘要服务失败");
    view.unmount();
    await act(async () => { await vi.advanceTimersByTimeAsync(5000); });
    expect(getJob).toHaveBeenCalledOnce();
    vi.useRealTimers();
  });
});
