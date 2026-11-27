import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError, apiClient } from "../api/client";
import { appEvents } from "../api/events";
import { clearBackendConnection, saveBackendConnection } from "../api/runtime";
import { BackendConnectionGate } from "./BackendConnectionGate";

vi.mock("../api/runtime", async (importOriginal) => ({
  ...await importOriginal<typeof import("../api/runtime")>(),
  isAndroidApp: () => true,
}));

describe("BackendConnectionGate", () => {
  beforeEach(() => clearBackendConnection());

  it("requires a backend connection on Android and enters after a real health check", async () => {
    const user = userEvent.setup();
    const health = vi.spyOn(apiClient, "getHealth").mockResolvedValue({ status: "ok", workers: {} });
    render(<BackendConnectionGate><div>研究台工作区</div></BackendConnectionGate>);

    expect(screen.getByRole("heading", { name: "连接你的研究服务" })).toBeInTheDocument();
    expect(screen.queryByText("研究台工作区")).not.toBeInTheDocument();
    await user.type(screen.getByLabelText("后端服务地址"), "http://192.168.1.10:8765");
    await user.type(screen.getByLabelText("访问令牌"), "synthetic-token");
    await user.click(screen.getByRole("button", { name: "保存并测试连接" }));

    expect(await screen.findByText("研究台工作区")).toBeInTheDocument();
    expect(health).toHaveBeenCalledOnce();
  });

  it("rejects an invalid backend URL before any network request", async () => {
    const user = userEvent.setup();
    const health = vi.spyOn(apiClient, "getHealth");
    render(<BackendConnectionGate><div>研究台工作区</div></BackendConnectionGate>);

    await user.type(screen.getByLabelText("后端服务地址"), "https://example.com/api/v1");
    await user.type(screen.getByLabelText("访问令牌"), "synthetic-token");
    await user.click(screen.getByRole("button", { name: "保存并测试连接" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("不要添加路径");
    expect(health).not.toHaveBeenCalled();
    expect(screen.queryByText("研究台工作区")).not.toBeInTheDocument();
  });

  it("returns to the connection gate when a saved Android token receives 401", async () => {
    saveBackendConnection({ baseUrl: "http://192.168.1.10:8765", accessToken: "rotated-token" });
    vi.spyOn(apiClient, "getHealth").mockRejectedValue(new ApiError("移动端访问令牌缺失或无效", 401));
    render(<BackendConnectionGate><div>研究台工作区</div></BackendConnectionGate>);

    expect(await screen.findByRole("heading", { name: "连接你的研究服务" })).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("移动端访问令牌缺失或无效");
  });

  it("returns to the connection gate on runtime unauthorized events", async () => {
    saveBackendConnection({ baseUrl: "http://192.168.1.10:8765", accessToken: "valid-token" });
    vi.spyOn(apiClient, "getHealth").mockResolvedValue({ status: "ok", workers: {} });
    render(<BackendConnectionGate><div>研究台工作区</div></BackendConnectionGate>);

    expect(screen.getByText("研究台工作区")).toBeInTheDocument();
    appEvents.emit("unauthorized", { message: "会话令牌已失效" });

    expect(await screen.findByRole("heading", { name: "连接你的研究服务" })).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("会话令牌已失效");
  });
});
