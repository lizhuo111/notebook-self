import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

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

  it("shows processing errors, retries the real route and can reload", async () => {
    const user = userEvent.setup();
    render(<JobCenter />);
    expect(await screen.findByText("ASR 提供方连接失败")).toBeVisible();
    expect(screen.getByText("analyze")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "重试任务" }));
    await waitFor(() => expect(apiClient.retryJob).toHaveBeenCalledExactlyOnceWith(job.id));
    await waitFor(() => expect(apiClient.listJobs).toHaveBeenCalledTimes(2));
    await user.click(screen.getByRole("button", { name: "重新加载任务" }));
    await waitFor(() => expect(apiClient.listJobs).toHaveBeenCalledTimes(3));
  });
});
