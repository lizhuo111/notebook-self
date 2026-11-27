import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError, apiClient } from "../api/client";
import { clearBackendConnection } from "../api/runtime";
import { BackendConnectionGate } from "./BackendConnectionGate";

vi.mock("../api/runtime", async (importOriginal) => ({
  ...await importOriginal<typeof import("../api/runtime")>(),
  isAndroidApp: () => false,
}));

describe("BackendConnectionGate on the public web", () => {
  beforeEach(() => clearBackendConnection());

  it("asks for a token after a 401 and enters after browser authentication", async () => {
    const user = userEvent.setup();
    const health = vi.spyOn(apiClient, "getHealth")
      .mockRejectedValueOnce(new ApiError("移动端访问令牌缺失或无效", 401))
      .mockResolvedValue({ status: "ok", workers: {} });
    render(<BackendConnectionGate><div>公开研究台</div></BackendConnectionGate>);

    expect(await screen.findByRole("heading", { name: "连接你的研究服务" })).toBeInTheDocument();
    expect(screen.getByLabelText("后端服务地址")).toHaveValue(window.location.origin);
    await user.type(screen.getByLabelText("访问令牌"), "synthetic-token");
    await user.click(screen.getByRole("button", { name: "保存并测试连接" }));

    expect(await screen.findByText("公开研究台")).toBeInTheDocument();
    expect(health).toHaveBeenCalledTimes(2);
  });
});
