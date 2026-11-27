import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { apiClient } from "../api/client";
import type { SetupStatus } from "../api/types";
import { setupStatus } from "../test/fixtures";
import { SetupPanel } from "./SetupPanel";

describe("SetupPanel", () => {
  beforeEach(() => {
    vi.spyOn(apiClient, "listPlatformAuth").mockResolvedValue([]);
  });

  it("shows read-only local files, provider defaults, redacted remote settings and authentication", async () => {
    const user = userEvent.setup();
    const secret = "synthetic-secret-that-must-not-render";
    vi.spyOn(apiClient, "getSetup").mockResolvedValue({
      ...setupStatus,
      llm: { ...setupStatus.llm, api_key: secret },
    } as SetupStatus);
    render(<SetupPanel onClose={vi.fn()} />);

    const dialog = await screen.findByRole("dialog", { name: "运行环境" });
    const overview = within(dialog).getByRole("region", { name: "配置概览" });
    expect(overview).toHaveTextContent("本地 FunASR（配置已就绪）");
    expect(within(dialog).queryByRole("region", { name: "本地 FunASR" })).not.toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: /运行环境与诊断/ }));

    const local = within(dialog).getByRole("region", { name: "本地 FunASR" });
    expect(within(local).getAllByText("文件已找到")).toHaveLength(7);
    expect(within(local).getByText("llama-funasr-cli")).toBeInTheDocument();
    expect(within(local).getByText("FunASR Encoder")).toBeInTheDocument();
    expect(within(local).getByText("Extract-Audio.ps1")).toBeInTheDocument();
    expect(within(local).getByText("Windows PowerShell")).toBeInTheDocument();
    expect(within(local).getByText("FFmpeg")).toBeInTheDocument();
    expect(local).toHaveTextContent("音频转换器：所需文件已找到");

    const remoteASR = within(dialog).getByRole("region", { name: "网络 ASR" });
    expect(remoteASR).toHaveTextContent("Systran/faster-whisper-large-v3");
    expect(remoteASR).toHaveTextContent("https://mozilla-ai-speaches-demo.hf.space/v1");
    expect(remoteASR).toHaveTextContent("匿名访问（无需 API 密钥）");
    const llm = within(dialog).getByRole("region", { name: "LLM 观点分析" });
    expect(llm).toHaveTextContent("kilo-auto/free");
    expect(llm).toHaveTextContent("https://api.kilo.ai/api/gateway");
    expect(llm).toHaveTextContent("API 密钥（已配置）");
    expect(within(dialog).getAllByText("未执行，此面板仅读取配置")).toHaveLength(2);

    expect(dialog).toHaveTextContent("修改配置后需重启");
    expect(dialog).toHaveTextContent("API 与模型配置只读，不提供在线保存或连接测试");
    expect(dialog).toHaveTextContent("保存后重启后端服务与后台工作进程");
    expect(within(dialog).queryByRole("button", { name: /保存|测试连接/ })).not.toBeInTheDocument();
    expect(dialog).not.toHaveTextContent(secret);
  });

  it("also accepts the optional anonymous_allowed compatibility field", async () => {
    const user = userEvent.setup();
    vi.spyOn(apiClient, "getSetup").mockResolvedValue({
      ...setupStatus,
      asr: {
        ...setupStatus.asr,
        openai: { ...setupStatus.asr.openai, anonymous: undefined, anonymous_allowed: true },
      },
    });
    render(<SetupPanel onClose={vi.fn()} />);

    await user.click(await screen.findByRole("button", { name: /运行环境与诊断/ }));
    const remoteASR = await screen.findByRole("region", { name: "网络 ASR" });
    expect(remoteASR).toHaveTextContent("匿名访问（无需 API 密钥）");
  });

  it("renders structured recommendations and unavailable file details", async () => {
    const user = userEvent.setup();
    vi.spyOn(apiClient, "getSetup").mockResolvedValue({
      ...setupStatus,
      status: "action_required",
      asr: {
        ...setupStatus.asr,
        default_provider_ready: false,
        local: {
          ...setupStatus.asr.local,
          ready: false,
          runtime: {
            ...setupStatus.asr.local.runtime,
            available: false,
            size_bytes: null,
            detail: "运行文件缺失",
          },
        },
      },
      recommendations: [{
        code: "local_asr_runtime_missing",
        message: "安装运行程序后重启服务。",
        setting: "FUNASR_ROOT",
      }],
    });
    render(<SetupPanel onClose={vi.fn()} />);

    await user.click(await screen.findByRole("button", { name: /运行环境与诊断/ }));
    const local = await screen.findByRole("region", { name: "本地 FunASR" });
    expect(local).toHaveTextContent("运行文件缺失");
    expect(local).toHaveTextContent("未就绪");
    const recommendations = screen.getByRole("region", { name: "配置建议" });
    expect(recommendations).toHaveTextContent("local_asr_runtime_missing");
    expect(recommendations).toHaveTextContent("FUNASR_ROOT");
    expect(recommendations).toHaveTextContent("安装运行程序后重启服务。");
  });

  it("surfaces setup failures and rereads without implying a connection test", async () => {
    const user = userEvent.setup();
    const getSetup = vi.spyOn(apiClient, "getSetup")
      .mockRejectedValueOnce(new Error("配置暂不可用"))
      .mockResolvedValueOnce(setupStatus);
    render(<SetupPanel onClose={vi.fn()} />);

    expect(await screen.findByRole("alert")).toHaveTextContent("配置暂不可用");
    await user.click(screen.getByRole("button", { name: "重新读取配置" }));

    await user.click(await screen.findByRole("button", { name: /运行环境与诊断/ }));
    expect(await screen.findByRole("region", { name: "网络 ASR" })).toBeInTheDocument();
    expect(getSetup).toHaveBeenCalledTimes(2);
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("allows on-demand connectivity verification for configured LLM and cloud ASR", async () => {
    const user = userEvent.setup();
    vi.spyOn(apiClient, "getSetup").mockResolvedValue(setupStatus);
    const probe = vi.spyOn(apiClient, "probeSetup").mockResolvedValue({
      target: "llm",
      ok: true,
      latency_ms: 42,
      detail: "LLM 连通正常，已返回有效响应（42 ms）",
      model: "kilo-auto/free",
      base_url: "https://api.kilo.ai/api/gateway",
    });
    render(<SetupPanel onClose={vi.fn()} />);

    await user.click(await screen.findByRole("button", { name: /运行环境与诊断/ }));
    await user.click(screen.getByRole("button", { name: "验证LLM 观点分析连通性" }));

    expect(probe).toHaveBeenCalledWith("llm");
    expect(await screen.findByRole("status")).toHaveTextContent("LLM 连通正常");
  });
});
