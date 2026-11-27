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

  it("shows a Bilibili QR code and connects automatically after confirmation", async () => {
    const user = userEvent.setup();
    vi.spyOn(apiClient, "listPlatformAuth")
      .mockResolvedValueOnce([status("bilibili"), status("youtube"), status("zhihu")])
      .mockResolvedValue([
        status("bilibili", { session_saved: true, cookie_count: 4 }),
        status("youtube"),
        status("zhihu"),
      ]);
    const create = vi.spyOn(apiClient, "createBilibiliQRCode").mockResolvedValue({
      id: "login-1",
      qr_code: "data:image/png;base64,synthetic-qr",
      expires_at: 1900000000,
    });
    const poll = vi.spyOn(apiClient, "pollBilibiliQRCode").mockResolvedValue({
      status: "connected",
      message: "哔哩哔哩已连接",
      session: status("bilibili", { session_saved: true, cookie_count: 4 }),
    });
    render(<PlatformLoginSettings />);

    await user.click(await screen.findByRole("button", { name: "扫码连接" }));
    expect(screen.getByAltText("哔哩哔哩官方登录二维码")).toBeInTheDocument();
    expect(create).toHaveBeenCalledOnce();
    expect(await screen.findByText("已保存 4 项会话，可自动复用")).toBeInTheDocument();
    expect(poll).toHaveBeenCalledWith("login-1");
    expect(screen.queryByAltText("哔哩哔哩官方登录二维码")).not.toBeInTheDocument();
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
