import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { apiClient } from "../api/client";
import { ImportDialog } from "./ImportDialog";

const imported = {
  id: "content-1",
  source_id: "source-1",
  title: "流动性文章",
  canonical_url: "https://example.test/article",
  visibility: "public",
};

describe("ImportDialog", () => {
  it("imports a single video and preserves the queued-processing message", async () => {
    const user = userEvent.setup();
    const importVideo = vi.spyOn(apiClient, "importVideo").mockResolvedValue({
      ...imported,
      external_id: "BV1",
      availability: "available",
    });
    render(<ImportDialog onClose={vi.fn()} onImported={vi.fn()} />);

    await user.type(screen.getByLabelText("视频链接"), "https://bilibili.com/video/BV1");
    await user.click(screen.getByRole("button", { name: "导入视频" }));

    expect(importVideo).toHaveBeenCalledWith("https://bilibili.com/video/BV1");
    expect(await screen.findByRole("status")).toHaveTextContent("已导入《流动性文章》");
  });

  it("imports WeChat URLs as a batch and reports partial failures", async () => {
    const user = userEvent.setup();
    const importWechat = vi.spyOn(apiClient, "importWechat").mockResolvedValue([
      { url: "https://mp.weixin.qq.com/s/ok", content: imported, error: null },
      { url: "https://mp.weixin.qq.com/s/bad", content: null, error: "正文提取失败" },
    ]);
    render(<ImportDialog onClose={vi.fn()} onImported={vi.fn()} />);

    await user.click(screen.getByRole("tab", { name: "公众号文章" }));
    await user.type(screen.getByLabelText("文章链接，每行一个"),
      "https://mp.weixin.qq.com/s/ok\nhttps://mp.weixin.qq.com/s/bad");
    await user.click(screen.getByRole("button", { name: "批量导入" }));

    expect(importWechat).toHaveBeenCalledWith([
      "https://mp.weixin.qq.com/s/ok", "https://mp.weixin.qq.com/s/bad",
    ]);
    expect(await screen.findByText("已导入《流动性文章》")).toBeInTheDocument();
    expect(screen.getByText("正文提取失败")).toBeInTheDocument();
  });

  it("uploads a local UTF-8 HTML or text file as private content", async () => {
    const user = userEvent.setup();
    const importLocal = vi.spyOn(apiClient, "importLocal").mockResolvedValue(imported);
    render(<ImportDialog onClose={vi.fn()} onImported={vi.fn()} />);

    await user.click(screen.getByRole("tab", { name: "本地文章" }));
    const file = new File(["<p>正文</p>"], "research.html", { type: "text/html" });
    await user.upload(screen.getByLabelText("HTML 或文本文件"), file);
    await user.clear(screen.getByLabelText("个人来源名称"));
    await user.type(screen.getByLabelText("个人来源名称"), "个人研究");
    const input = screen.getByLabelText("HTML 或文本文件") as HTMLInputElement;
    expect(input.files).toHaveLength(1);
    fireEvent.submit(input.form!);

    expect(importLocal).toHaveBeenCalledWith(expect.any(FormData));
    const body = importLocal.mock.calls[0][0] as FormData;
    expect(body.get("file")).toBe(file);
    expect(body.get("source_name")).toBe("个人研究");
    expect(await screen.findByRole("status")).toHaveTextContent("已导入《流动性文章》");
  });
});
