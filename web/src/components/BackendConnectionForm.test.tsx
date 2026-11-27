import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { apiClient } from "../api/client";
import { clearBackendConnection, getBackendConnection, saveBackendConnection } from "../api/runtime";
import { BackendConnectionForm } from "./BackendConnectionForm";

describe("BackendConnectionForm", () => {
  beforeEach(() => clearBackendConnection());

  it("saves and tests the connection before entering the workspace", async () => {
    const user = userEvent.setup();
    const health = vi.spyOn(apiClient, "getHealth").mockResolvedValue({ status: "ok", workers: {} });
    const onConnected = vi.fn();
    render(<BackendConnectionForm onConnected={onConnected} />);

    await user.type(screen.getByLabelText("后端服务地址"), "http://192.168.1.10:8765");
    await user.type(screen.getByLabelText("访问令牌"), "synthetic-token");
    await user.click(screen.getByRole("button", { name: "保存并测试连接" }));

    expect(health).toHaveBeenCalledOnce();
    expect(onConnected).toHaveBeenCalledOnce();
    expect(screen.getByRole("status")).toHaveTextContent("后端连接成功");
  });

  it("rejects a response that is not the expected healthy backend", async () => {
    const user = userEvent.setup();
    vi.spyOn(apiClient, "getHealth").mockResolvedValue({ status: "degraded", workers: {} });
    const onConnected = vi.fn();
    render(<BackendConnectionForm onConnected={onConnected} />);

    await user.type(screen.getByLabelText("后端服务地址"), "http://192.168.1.10:8765");
    await user.type(screen.getByLabelText("访问令牌"), "synthetic-token");
    await user.click(screen.getByRole("button", { name: "保存并测试连接" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("服务健康检查未通过");
    expect(onConnected).not.toHaveBeenCalled();
  });

  it("does not enter the workspace when the health check fails", async () => {
    const user = userEvent.setup();
    vi.spyOn(apiClient, "getHealth").mockRejectedValue(new Error("连接被拒绝"));
    const onConnected = vi.fn();
    render(<BackendConnectionForm onConnected={onConnected} />);

    await user.type(screen.getByLabelText("后端服务地址"), "http://192.168.1.10:8765");
    await user.type(screen.getByLabelText("访问令牌"), "synthetic-token");
    await user.click(screen.getByRole("button", { name: "保存并测试连接" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("连接被拒绝");
    expect(onConnected).not.toHaveBeenCalled();
    expect(getBackendConnection()).toEqual({ baseUrl: "", accessToken: "" });
  });

  it("preserves the existing saved connection when testing a new connection fails", async () => {
    const user = userEvent.setup();
    saveBackendConnection({ baseUrl: "http://192.168.1.10:8765", accessToken: "valid-token" });
    const health = vi.spyOn(apiClient, "getHealth").mockRejectedValue(new Error("移动端访问令牌缺失或无效"));
    const onConnected = vi.fn();
    render(<BackendConnectionForm onConnected={onConnected} />);

    const urlInput = screen.getByLabelText("后端服务地址");
    const tokenInput = screen.getByLabelText("访问令牌");
    await user.clear(urlInput);
    await user.type(urlInput, "http://192.168.1.99:8765");
    await user.clear(tokenInput);
    await user.type(tokenInput, "wrong-token");
    await user.click(screen.getByRole("button", { name: "保存并测试连接" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("移动端访问令牌缺失或无效");
    expect(health).toHaveBeenCalledWith({ baseUrl: "http://192.168.1.99:8765", accessToken: "wrong-token" });
    expect(onConnected).not.toHaveBeenCalled();
    expect(getBackendConnection()).toEqual({ baseUrl: "http://192.168.1.10:8765", accessToken: "valid-token" });
  });
});
