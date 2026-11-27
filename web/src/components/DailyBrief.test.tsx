import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { apiClient } from "../api/client";
import { appEvents } from "../api/events";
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

  it("keeps long briefs compact and expands all highlights on demand", async () => {
    const user = userEvent.setup();
    const highlights = Array.from({ length: 5 }, (_, index) => ({
      text: `重点 ${index + 1}`,
      viewpoint_id: `viewpoint-${index + 1}`,
      content_id: "content-1",
    }));
    render(<DailyBrief brief={{ ...brief, highlights }} loading={false} refreshing={false} error={null} onRefresh={vi.fn()} onSelect={vi.fn()} />);

    expect(screen.getByText("重点 2")).toBeInTheDocument();
    expect(screen.queryByText("重点 3")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "展开其余 3 条重点" }));
    expect(screen.getByText("重点 5")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "收起重点" }));
    expect(screen.queryByText("重点 4")).not.toBeInTheDocument();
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

  it("triggers a backend refresh even when the brief is already ready", async () => {
    const user = userEvent.setup();
    const getBrief = vi.spyOn(apiClient, "getBrief")
      .mockResolvedValueOnce(brief)
      .mockResolvedValueOnce({ ...brief, summary: "最新刷新的今日简报" });
    const refreshBrief = vi.spyOn(apiClient, "refreshBrief").mockResolvedValue({
      ...job, status: "succeeded",
    });
    render(<BriefConsumer />);

    expect(await screen.findByText("今日作者观点概览")).toBeInTheDocument();
    expect(refreshBrief).not.toHaveBeenCalled();

    await user.click(screen.getByRole("button", { name: "刷新简报" }));

    expect(await screen.findByText("最新刷新的今日简报")).toBeInTheDocument();
    expect(refreshBrief).toHaveBeenCalledOnce();
    expect(getBrief).toHaveBeenCalledTimes(2);
  });

  it("stops polling immediately when a queued brief job enters retry backoff", async () => {
    vi.useFakeTimers();
    vi.spyOn(apiClient, "getBrief").mockResolvedValue({ ...brief, status: "missing" });
    vi.spyOn(apiClient, "refreshBrief").mockResolvedValue(job);
    const getJob = vi.spyOn(apiClient, "getJob").mockResolvedValue({
      ...job,
      status: "queued",
      attempt: 1,
      last_error: "尚未配置 OpenAI 兼容 LLM 的 API 密钥",
      last_failed_at: "2026-11-26T03:00:05Z",
      run_after: "2026-11-26T03:01:05Z",
    });
    render(<BriefConsumer />);
    await act(async () => { await Promise.resolve(); });

    await act(async () => { await vi.advanceTimersByTimeAsync(500); });

    expect(screen.getByRole("alert")).toHaveTextContent("尚未配置 OpenAI 兼容 LLM 的 API 密钥");
    await act(async () => { await vi.advanceTimersByTimeAsync(10_000); });
    expect(getJob).toHaveBeenCalledOnce();
    vi.useRealTimers();
  });

  it("syncs stale brief state when a viewpoint edit invalidates the brief without forcing LLM regeneration", async () => {
    const getBrief = vi.spyOn(apiClient, "getBrief")
      .mockResolvedValueOnce(brief)
      .mockResolvedValueOnce({ ...brief, status: "stale", is_stale: true });
    const refreshBrief = vi.spyOn(apiClient, "refreshBrief");
    render(<BriefConsumer />);

    expect(await screen.findByText("今日作者观点概览")).toBeInTheDocument();
    act(() => {
      appEvents.emit("brief-invalidated", { contentId: "content-1" });
    });

    expect(await screen.findByText("内容或观点已更新，简报需要刷新。")).toBeInTheDocument();
    expect(getBrief).toHaveBeenCalledTimes(2);
    expect(refreshBrief).not.toHaveBeenCalled();
  });
});
