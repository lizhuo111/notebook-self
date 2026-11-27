import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { apiClient } from "../api/client";
import { ServiceStatus } from "./ServiceStatus";

describe("ServiceStatus", () => {
  it("reports API and worker health and can be checked again", async () => {
    const user = userEvent.setup();
    const getHealth = vi.spyOn(apiClient, "getHealth").mockResolvedValue({
      status: "ok",
      workers: { general: { running: true, last_error: null } },
    });
    render(<ServiceStatus />);

    const status = await screen.findByRole("button", { name: "服务正常，点击重新检查" });
    expect(status).toHaveAttribute("title", expect.stringContaining("1/1 个后台工作进程"));
    await user.click(status);
    expect(await screen.findByRole("button", { name: "服务正常，点击重新检查" })).toBeInTheDocument();
    expect(getHealth).toHaveBeenCalledTimes(2);
  });

  it("shows an unavailable service instead of implying that it is healthy", async () => {
    vi.spyOn(apiClient, "getHealth").mockRejectedValue(new Error("连接失败"));
    render(<ServiceStatus />);

    expect(await screen.findByRole("button", { name: "服务不可用，点击重新检查" })).toBeInTheDocument();
  });
});
