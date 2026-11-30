import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { apiClient } from "../api/client";
import type { QueueSummary } from "../api/types";
import { job } from "../test/fixtures";
import { JobCenter } from "./JobCenter";

vi.mock("../api/client", () => ({
  apiClient: {
    listJobs: vi.fn(),
    retryJob: vi.fn(),
    dismissJob: vi.fn(),
    listBatches: vi.fn(),
    getQueueSummary: vi.fn(),
  },
}));

function makeSummary(tasks: NonNullable<QueueSummary["tasks"]>): QueueSummary {
  const running = tasks.filter((t) => t.status === "running").length;
  const queued = tasks.filter((t) => t.status === "queued").length;
  const failed = tasks.filter((t) => t.status === "failed").length;
  return {
    running,
    queued,
    active: running + queued,
    succeeded: 10,
    failed,
    cancelled: 0,
    total: 10 + running + queued + failed,
    completed: 10 + failed,
    progress_percent: 80,
    wave_total: running + queued,
    wave_completed: 0,
    wave_succeeded: 0,
    wave_failed: 0,
    wave_active: running + queued,
    wave_progress_percent: 0,
    active_batches: 0,
    stages: [],
    active_jobs: [],
    tasks,
  };
}

describe("JobCenter", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(apiClient.listJobs).mockResolvedValue([]);
    vi.mocked(apiClient.listBatches).mockResolvedValue([]);
    vi.mocked(apiClient.retryJob).mockResolvedValue({ ...job, kind: "analyze", status: "queued", content_id: "content-1" });
    vi.mocked(apiClient.dismissJob).mockResolvedValue(undefined);
    vi.mocked(apiClient.getQueueSummary).mockResolvedValue(
      makeSummary([
        {
          job_id: job.id,
          kind: "transcribe",
          status: "failed",
          title: "美联储降息后的流动性去向",
          source_name: "宏观观察站",
          content_id: "content-1",
          stage_label: "转录失败",
          progress_percent: null,
          progress_detail: null,
          queue_position: null,
          retry_backoff: false,
          run_after: job.run_after,
          last_error: "ASR 提供方连接失败",
          updated_at: job.updated_at,
        },
      ]),
    );
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("shows failed tasks with retry and dismiss actions and hides succeeded items", async () => {
    const user = userEvent.setup();
    render(<JobCenter />);
    expect(await screen.findByText("ASR 提供方连接失败")).toBeVisible();
    expect(screen.getByText("转录失败")).toBeInTheDocument();
    expect(screen.queryByText("已完成")).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "重试" }));
    await waitFor(() => expect(apiClient.retryJob).toHaveBeenCalledExactlyOnceWith(job.id));
    expect(await screen.findByText("「美联储降息后的流动性去向」已重新加入队列。")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "移除" }));
    await waitFor(() => expect(apiClient.dismissJob).toHaveBeenCalledExactlyOnceWith(job.id));
  });

  it("renders per-stage progress percentage for download/transcribe and stage-only label for summarize", async () => {
    const onSelectContent = vi.fn();
    const user = userEvent.setup();
    vi.mocked(apiClient.getQueueSummary).mockResolvedValue(
      makeSummary([
        {
          job_id: "j-dl",
          kind: "download",
          status: "running",
          title: "十月经济数据拆解",
          source_name: "宏观观察站",
          content_id: "c-1",
          stage_label: "正在下载",
          progress_percent: 64,
          progress_detail: "12.8 MB / 20.0 MB",
          queue_position: null,
          retry_backoff: false,
          run_after: job.run_after,
          last_error: null,
          updated_at: job.updated_at,
        },
        {
          job_id: "j-asr",
          kind: "transcribe",
          status: "running",
          title: "央行货币政策报告",
          source_name: "宏观观察站",
          content_id: "c-2",
          stage_label: "正在转录",
          progress_percent: 50,
          progress_detail: "已转录 12/24 段",
          queue_position: null,
          retry_backoff: false,
          run_after: job.run_after,
          last_error: null,
          updated_at: job.updated_at,
        },
        {
          job_id: "j-sum",
          kind: "analyze",
          status: "running",
          title: "财政刺激规模评估",
          source_name: "宏观观察站",
          content_id: "c-3",
          stage_label: "正在总结",
          progress_percent: null,
          progress_detail: null,
          queue_position: null,
          retry_backoff: false,
          run_after: job.run_after,
          last_error: null,
          updated_at: job.updated_at,
        },
        {
          job_id: "j-q1",
          kind: "transcribe",
          status: "queued",
          title: "排在后面的视频",
          source_name: "财经笔记",
          content_id: "c-4",
          stage_label: "等待转录",
          progress_percent: null,
          progress_detail: null,
          queue_position: 1,
          retry_backoff: false,
          run_after: job.run_after,
          last_error: null,
          updated_at: job.updated_at,
        },
      ]),
    );

    render(<JobCenter onSelectContent={onSelectContent} />);

    expect(await screen.findByText("正在下载 64% · 12.8 MB / 20.0 MB")).toBeInTheDocument();
    expect(screen.getByText("正在转录 50% · 已转录 12/24 段")).toBeInTheDocument();
    expect(screen.getByText("正在总结…")).toBeInTheDocument();
    expect(screen.getByText("等待转录 · 排队第 1 位")).toBeInTheDocument();

    expect(screen.getByRole("progressbar", { name: "十月经济数据拆解进度" })).toHaveAttribute("aria-valuenow", "64");
    expect(screen.getByRole("progressbar", { name: "央行货币政策报告进度" })).toHaveAttribute("aria-valuenow", "50");
    expect(screen.getByRole("progressbar", { name: "财政刺激规模评估进度" })).not.toHaveAttribute("aria-valuenow");

    await user.click(screen.getByRole("button", { name: "十月经济数据拆解" }));
    expect(onSelectContent).toHaveBeenCalledWith("c-1");
  });

  it("polls every 2 seconds while tasks are active and stops once queue clears", async () => {
    vi.useFakeTimers();
    vi.mocked(apiClient.getQueueSummary).mockResolvedValue(
      makeSummary([
        {
          job_id: "j-run",
          kind: "transcribe",
          status: "running",
          title: "测试视频",
          source_name: "宏观观察站",
          content_id: "c-1",
          stage_label: "正在转录",
          progress_percent: 30,
          progress_detail: null,
          queue_position: null,
          retry_backoff: false,
          run_after: job.run_after,
          last_error: null,
          updated_at: job.updated_at,
        },
      ]),
    );

    render(<JobCenter />);
    await act(async () => {
      await Promise.resolve();
    });

    expect(screen.getByText("正在转录 30%")).toBeInTheDocument();
    expect(apiClient.getQueueSummary).toHaveBeenCalledTimes(1);

    vi.mocked(apiClient.getQueueSummary).mockResolvedValue(makeSummary([]));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(2_000);
    });
    expect(apiClient.getQueueSummary).toHaveBeenCalledTimes(2);
    expect(screen.getByText("当前没有进行中或失败的任务")).toBeInTheDocument();

    await act(async () => {
      await vi.advanceTimersByTimeAsync(6_000);
    });
    expect(apiClient.getQueueSummary).toHaveBeenCalledTimes(2);
  });
});
