import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { apiClient } from "../api/client";
import { job } from "../test/fixtures";
import { JobCenter } from "./JobCenter";

vi.mock("../api/client", () => ({
  apiClient: { listJobs: vi.fn(), retryJob: vi.fn() },
}));

describe("JobCenter", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(apiClient.listJobs).mockResolvedValue([
      { ...job, kind: "analyze", status: "failed", last_error: "ASR 提供方连接失败", content_id: "content-1" },
    ]);
    vi.mocked(apiClient.retryJob).mockResolvedValue({ ...job, kind: "analyze", status: "queued", content_id: "content-1" });
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("shows Chinese job types and processing errors, retries the real route and can reload", async () => {
    const user = userEvent.setup();
    render(<JobCenter />);
    expect(await screen.findByText("ASR 提供方连接失败")).toBeVisible();
    expect(screen.getByText("观点分析")).toBeInTheDocument();
    expect(screen.queryByText("analyze")).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "重试任务" }));
    await waitFor(() => expect(apiClient.retryJob).toHaveBeenCalledExactlyOnceWith(job.id));
    expect(await screen.findByText("观点分析已重新排队，请等待后台处理。")).toBeInTheDocument();
    await waitFor(() => expect(apiClient.listJobs).toHaveBeenCalledTimes(2));
    const reloadButton = screen.getByRole("button", { name: "重新加载任务" });
    await waitFor(() => expect(reloadButton).toBeEnabled());
    await user.click(reloadButton);
    await waitFor(() => expect(apiClient.listJobs).toHaveBeenCalledTimes(3));
  });

  it("keeps a retry failure visible and allows another attempt", async () => {
    const user = userEvent.setup();
    vi.mocked(apiClient.retryJob).mockRejectedValueOnce(new Error("任务服务暂时繁忙"));
    render(<JobCenter />);
    await user.click(await screen.findByRole("button", { name: "重试任务" }));

    expect(await screen.findByText("重试失败：任务服务暂时繁忙")).toBeVisible();
    expect(screen.getByRole("button", { name: "重试任务" })).toBeEnabled();
  });

  it("polls active jobs and stops when every job reaches a terminal state", async () => {
    vi.useFakeTimers();
    vi.mocked(apiClient.listJobs).mockResolvedValue([
      { ...job, kind: "transcribe", status: "running", last_error: null },
    ]);
    render(<JobCenter />);
    await act(async () => {
      await Promise.resolve();
    });

    expect(screen.getByText("语音转写")).toBeInTheDocument();
    expect(screen.getByText("1 项任务等待或处理中，每 5 秒自动刷新")).toBeInTheDocument();
    expect(apiClient.listJobs).toHaveBeenCalledTimes(1);

    vi.mocked(apiClient.listJobs).mockResolvedValue([
      { ...job, kind: "transcribe", status: "succeeded", last_error: null },
    ]);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(5_000);
    });
    expect(apiClient.listJobs).toHaveBeenCalledTimes(2);
    expect(screen.getByText("已完成")).toBeInTheDocument();

    await act(async () => {
      await vi.advanceTimersByTimeAsync(10_000);
    });
    expect(apiClient.listJobs).toHaveBeenCalledTimes(2);
  });

  it("shows linked content target, backoff error details, and navigates to associated content", async () => {
    const user = userEvent.setup();
    const onSelectContent = vi.fn();
    vi.mocked(apiClient.listJobs).mockResolvedValue([
      {
        ...job,
        kind: "analyze",
        status: "queued",
        attempt: 2,
        content_id: "content-99",
        content_title: "财政政策深度拆解",
        source_name: "宏观观察站",
        last_error: "LLM 临时超时",
        last_failed_at: "2026-11-26T03:00:10Z",
        run_after: "2026-11-26T03:05:10Z",
      },
    ]);

    render(<JobCenter onSelectContent={onSelectContent} />);

    expect(await screen.findByText("等待自动重试")).toBeInTheDocument();
    expect(screen.getByText("财政政策深度拆解")).toBeInTheDocument();
    expect(screen.getByText("宏观观察站")).toBeInTheDocument();
    expect(screen.getByText("LLM 临时超时")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "查看关联内容" }));
    expect(onSelectContent).toHaveBeenCalledWith("content-99");
  });
});
