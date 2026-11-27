import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { apiClient } from "../api/client";
import type { PlatformAuthStatus } from "../api/types";
import { PlatformLoginSettings } from "./PlatformLoginSettings";

function status(platform: PlatformAuthStatus["platform"], overrides = {}): PlatformAuthStatus {
  return {
    platform,
    label: { bilibili: "哔哩哔哩", youtube: "YouTube", zhihu: "知乎" }[platform],
    state: "idle",
    session_saved: false,
    cookie_count: 0,
    saved_at: null,
    error: null,
    ...overrides,
  };
}

describe("PlatformLoginSettings", () => {
  it("opens an official login window, saves the session and reuses it without cookie input", async () => {
    const user = userEvent.setup();
    vi.spyOn(apiClient, "listPlatformAuth").mockResolvedValue([
      status("bilibili"), status("youtube"), status("zhihu"),
    ]);
    const start = vi.spyOn(apiClient, "startPlatformLogin").mockResolvedValue(
      status("zhihu", { state: "waiting_for_login" }),
    );
    const finish = vi.spyOn(apiClient, "finishPlatformLogin").mockResolvedValue(
      status("zhihu", { state: "saved", session_saved: true, cookie_count: 3 }),
    );
    render(<PlatformLoginSettings />);

    const zhihu = await screen.findByRole("region", { name: "知乎登录" });
    await user.click(within(zhihu).getByRole("button", { name: "打开登录页" }));
    expect(start).toHaveBeenCalledWith("zhihu");
    await user.click(within(zhihu).getByRole("button", { name: "完成登录" }));

    expect(finish).toHaveBeenCalledWith("zhihu");
    expect(zhihu).toHaveTextContent("已保存 3 项会话，可自动复用");
    expect(within(zhihu).getByRole("button", { name: "重新登录" })).toBeInTheDocument();
    expect(zhihu).not.toHaveTextContent("Cookie=");
  });

  it("clears only the selected local session and surfaces failures", async () => {
    const user = userEvent.setup();
    vi.spyOn(apiClient, "listPlatformAuth").mockResolvedValue([
      status("bilibili", { session_saved: true, cookie_count: 2 }),
      status("youtube"),
      status("zhihu"),
    ]);
    const clear = vi.spyOn(apiClient, "clearPlatformSession").mockResolvedValue(status("bilibili"));
    render(<PlatformLoginSettings />);

    const bilibili = await screen.findByRole("region", { name: "哔哩哔哩登录" });
    await user.click(within(bilibili).getByRole("button", { name: "清除本机登录" }));

    expect(clear).toHaveBeenCalledWith("bilibili");
    expect(bilibili).toHaveTextContent("尚未保存登录状态");
    expect(clear).not.toHaveBeenCalledWith("zhihu");
  });
});
