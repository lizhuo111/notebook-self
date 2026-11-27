import { useState } from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { apiClient } from "../api/client";
import { setupStatus } from "../test/fixtures";
import { ImportDialog } from "./ImportDialog";

const imported = {
  id: "content-1",
  source_id: "source-1",
  title: "流动性文章",
  canonical_url: "https://example.test/article",
  visibility: "public",
};

const zhihuAnswersResult = {
  source: {
    source_id: "source-zhihu",
    name: "刘看山",
    canonical_url: "https://www.zhihu.com/people/liu-kan-shan",
  },
  items: [
    {
      id: "zhihu-1",
      source_id: "source-zhihu",
      external_id: "answer-1",
      title: "第一条回答",
      canonical_url: "https://www.zhihu.com/question/1/answer/1",
      availability: "available",
      content_type: "article",
    },
    {
      id: "zhihu-2",
      source_id: "source-zhihu",
      external_id: "answer-2",
      title: "第二条回答",
      canonical_url: "https://www.zhihu.com/question/2/answer/2",
      availability: "available",
      content_type: "article",
    },
  ],
  errors: [{ url: "https://www.zhihu.com/question/3/answer/3", error: "正文为空" }],
};

function ImportDialogHarness() {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button type="button" onClick={() => setOpen(true)}>打开导入</button>
      {open && <ImportDialog
        onClose={() => setOpen(false)}
        onImported={vi.fn()}
        onShowJobs={vi.fn()}
      />}
    </>
  );
}

describe("ImportDialog", () => {
  beforeEach(() => {
    vi.spyOn(apiClient, "getSetup").mockResolvedValue(setupStatus);
  });

  it("imports a single video and links the queued-processing message to the job center", async () => {
    const user = userEvent.setup();
    const onShowJobs = vi.fn();
    const importVideo = vi.spyOn(apiClient, "importVideo").mockResolvedValue({
      ...imported,
      external_id: "BV1",
      availability: "available",
    });
    render(<ImportDialog onClose={vi.fn()} onImported={vi.fn()} onShowJobs={onShowJobs} />);

    await user.type(screen.getByLabelText("视频链接"), "https://bilibili.com/video/BV1");
    await user.click(screen.getByRole("button", { name: "导入视频" }));

    expect(importVideo).toHaveBeenCalledWith("https://bilibili.com/video/BV1");
    expect(await screen.findByRole("status")).toHaveTextContent("已导入《流动性文章》，下载任务已排队");
    expect(screen.getByText("接下来")).toBeInTheDocument();
    expect(screen.getByText(/下载、语音转写和观点分析/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "查看任务中心" }));
    expect(onShowJobs).toHaveBeenCalledOnce();
  });

  it("sends an explicit network provider and warns that audio leaves the machine", async () => {
    const user = userEvent.setup();
    const importVideo = vi.spyOn(apiClient, "importVideo").mockResolvedValue({
      ...imported,
      external_id: "BV1",
      availability: "available",
    });
    render(<ImportDialog onClose={vi.fn()} onImported={vi.fn()} onShowJobs={vi.fn()} />);

    const provider = screen.getByLabelText("语音转写方式");
    await user.selectOptions(provider, "openai");
    expect(screen.getByText(/音频会发送到第三方服务/)).toBeInTheDocument();
    expect(await screen.findByText(/尚未测试实际转写或连接/)).toBeInTheDocument();
    await user.type(screen.getByLabelText("视频链接"), "https://bilibili.com/video/BV1");
    await user.click(screen.getByRole("button", { name: "导入视频" }));

    expect(importVideo).toHaveBeenCalledWith("https://bilibili.com/video/BV1", "openai");
    expect(await screen.findByRole("status")).toHaveTextContent("下载任务已排队");
  });

  it("marks and disables unavailable providers without blocking other ready choices", async () => {
    const user = userEvent.setup();
    vi.mocked(apiClient.getSetup).mockResolvedValue({
      ...setupStatus,
      status: "action_required",
      asr: {
        ...setupStatus.asr,
        default_provider_ready: false,
        local: { ...setupStatus.asr.local, ready: false },
      },
    });
    render(<ImportDialog onClose={vi.fn()} onImported={vi.fn()} onShowJobs={vi.fn()} />);

    const local = await screen.findByRole("option", { name: "本地 FunASR（未就绪）" });
    expect(local).toBeDisabled();
    expect(screen.getByRole("button", { name: "导入视频" })).toBeDisabled();
    expect(screen.getByText(/本地 FunASR 未就绪/)).toBeInTheDocument();

    await user.selectOptions(screen.getByLabelText("语音转写方式"), "openai");
    expect(screen.getByRole("button", { name: "导入视频" })).toBeEnabled();
    expect(screen.getByText(/音频会发送到第三方服务/)).toBeInTheDocument();
  });

  it("validates supported video links before calling the import API", async () => {
    const user = userEvent.setup();
    const importVideo = vi.spyOn(apiClient, "importVideo").mockResolvedValue({
      ...imported,
      external_id: "video-1",
      availability: "available",
    });
    render(<ImportDialog onClose={vi.fn()} onImported={vi.fn()} onShowJobs={vi.fn()} />);

    await user.type(screen.getByLabelText("视频链接"), "https://example.com/video/BV1");
    await user.click(screen.getByRole("button", { name: "导入视频" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("仅支持 YouTube 或 B 站的视频链接");
    expect(screen.getByLabelText("视频链接")).toHaveAttribute("aria-invalid", "true");
    expect(importVideo).not.toHaveBeenCalled();
  });

  it("does not claim a download was queued for an unavailable video", async () => {
    const user = userEvent.setup();
    vi.spyOn(apiClient, "importVideo").mockResolvedValue({
      ...imported,
      external_id: "BV1",
      availability: "private",
    });
    render(<ImportDialog onClose={vi.fn()} onImported={vi.fn()} onShowJobs={vi.fn()} />);

    await user.type(screen.getByLabelText("视频链接"), "https://www.bilibili.com/video/BV1HhnM62ER1/");
    await user.click(screen.getByRole("button", { name: "导入视频" }));

    expect(await screen.findByRole("status")).toHaveTextContent("私有视频");
    expect(screen.getByRole("status")).toHaveTextContent("未创建下载任务");
    expect(screen.queryByRole("button", { name: "查看任务中心" })).not.toBeInTheDocument();
  });

  it("manages dialog focus, keyboard tabs, Escape and trigger focus restoration", async () => {
    const user = userEvent.setup();
    render(<ImportDialogHarness />);
    const trigger = screen.getByRole("button", { name: "打开导入" });
    await user.click(trigger);

    expect(screen.getByLabelText("视频链接")).toHaveFocus();
    const close = screen.getByRole("button", { name: "关闭导入" });
    close.focus();
    await user.tab({ shift: true });
    expect(screen.getByRole("button", { name: "导入视频" })).toHaveFocus();
    await user.tab();
    expect(close).toHaveFocus();

    const videoTab = screen.getByRole("tab", { name: "单个视频" });
    videoTab.focus();
    await user.keyboard("{ArrowRight}");
    expect(screen.getByRole("tab", { name: "公众号文章" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("tab", { name: "公众号文章" })).toHaveFocus();

    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(trigger).toHaveFocus();
  });

  it("imports WeChat URLs as a batch and reports partial failures", async () => {
    const user = userEvent.setup();
    const importWechat = vi.spyOn(apiClient, "importWechat").mockResolvedValue([
      { url: "https://mp.weixin.qq.com/s/ok", content: imported, error: null },
      { url: "https://mp.weixin.qq.com/s/bad", content: null, error: "正文提取失败" },
    ]);
    render(<ImportDialog onClose={vi.fn()} onImported={vi.fn()} onShowJobs={vi.fn()} />);

    await user.click(screen.getByRole("tab", { name: "公众号文章" }));
    await user.type(screen.getByLabelText("文章链接，每行一个"),
      "https://mp.weixin.qq.com/s/ok\nhttps://mp.weixin.qq.com/s/bad");
    await user.click(screen.getByRole("button", { name: "批量导入" }));

    expect(importWechat).toHaveBeenCalledWith([
      "https://mp.weixin.qq.com/s/ok", "https://mp.weixin.qq.com/s/bad",
    ]);
    expect(await screen.findByText("已导入《流动性文章》")).toBeInTheDocument();
    expect(screen.getByText("正文提取失败")).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("已导入 1 篇文章，1 篇失败");
  });

  it("uploads a local UTF-8 HTML or text file as private content", async () => {
    const user = userEvent.setup();
    const importLocal = vi.spyOn(apiClient, "importLocal").mockResolvedValue(imported);
    render(<ImportDialog onClose={vi.fn()} onImported={vi.fn()} onShowJobs={vi.fn()} />);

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

  it("defaults to blogger mode, imports the reported answer count and lists partial failures", async () => {
    const user = userEvent.setup();
    const onImported = vi.fn();
    const onShowJobs = vi.fn();
    const importAnswers = vi.spyOn(apiClient, "importZhihuAnswers").mockResolvedValue(zhihuAnswersResult);
    render(<ImportDialog onClose={vi.fn()} onImported={onImported} onShowJobs={onShowJobs} />);

    await user.click(screen.getByRole("tab", { name: "知乎回答" }));
    expect(screen.getByRole("heading", { name: "按博主名字获取回答" })).toBeInTheDocument();
    expect(screen.getByLabelText("知乎博主名字")).toBeInTheDocument();
    expect(screen.queryByLabelText("知乎回答链接")).not.toBeInTheDocument();
    expect(screen.getByText(/获取该博主最近20条回答/)).toBeInTheDocument();
    expect(screen.getByText(/匿名访问受限时/)).toHaveTextContent("在“设置 / 平台登录”登录一次");
    expect(screen.getByRole("tabpanel", { name: "知乎回答" })).not.toHaveTextContent("下载");
    expect(screen.getByRole("tabpanel", { name: "知乎回答" })).not.toHaveTextContent("转写");

    await user.type(screen.getByLabelText("知乎博主名字"), "  刘看山  ");
    await user.click(screen.getByRole("button", { name: "获取最近 20 条回答" }));

    expect(importAnswers).toHaveBeenCalledWith("刘看山");
    expect(await screen.findByRole("status")).toHaveTextContent("已从知乎博主“刘看山”入库 2 条回答，1 条失败；成功内容的观点分析任务已排队");
    expect(screen.getByRole("region", { name: "知乎回答失败项" })).toHaveTextContent("https://www.zhihu.com/question/3/answer/3");
    expect(screen.getByRole("region", { name: "知乎回答失败项" })).toHaveTextContent("正文为空");
    expect(onImported).toHaveBeenCalledOnce();
    expect(screen.getByLabelText("知乎博主名字")).toHaveValue("");
    await user.click(screen.getByRole("button", { name: "查看任务中心" }));
    expect(onShowJobs).toHaveBeenCalledOnce();
  });

  it("validates blank and unreasonably long Zhihu blogger names before requesting", async () => {
    const user = userEvent.setup();
    const importAnswers = vi.spyOn(apiClient, "importZhihuAnswers");
    render(<ImportDialog onClose={vi.fn()} onImported={vi.fn()} onShowJobs={vi.fn()} />);

    await user.click(screen.getByRole("tab", { name: "知乎回答" }));
    const nameInput = screen.getByLabelText("知乎博主名字");
    await user.click(screen.getByRole("button", { name: "获取最近 20 条回答" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("请输入知乎博主名字");
    expect(nameInput).toHaveAttribute("aria-invalid", "true");

    await user.type(nameInput, "   ");
    await user.click(screen.getByRole("button", { name: "获取最近 20 条回答" }));
    expect(screen.getByRole("alert")).toHaveTextContent("请输入知乎博主名字");

    fireEvent.change(nameInput, { target: { value: "博".repeat(81) } });
    await user.click(screen.getByRole("button", { name: "获取最近 20 条回答" }));
    expect(screen.getByRole("alert")).toHaveTextContent("知乎博主名字不能超过 80 个字符");
    expect(importAnswers).not.toHaveBeenCalled();
  });

  it("does not report success or refresh imported content when no Zhihu answers were stored", async () => {
    const user = userEvent.setup();
    const onImported = vi.fn();
    vi.spyOn(apiClient, "importZhihuAnswers").mockResolvedValue({ ...zhihuAnswersResult, items: [] });
    render(<ImportDialog onClose={vi.fn()} onImported={onImported} onShowJobs={vi.fn()} />);

    await user.click(screen.getByRole("tab", { name: "知乎回答" }));
    await user.type(screen.getByLabelText("知乎博主名字"), "刘看山");
    await user.click(screen.getByRole("button", { name: "获取最近 20 条回答" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("未从知乎博主“刘看山”入库任何回答，请查看失败原因");
    expect(screen.getByText("正文为空")).toBeInTheDocument();
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "查看任务中心" })).not.toBeInTheDocument();
    expect(onImported).not.toHaveBeenCalled();
  });

  it("surfaces a failed blogger lookup without inventing an imported source", async () => {
    const user = userEvent.setup();
    const onImported = vi.fn();
    vi.spyOn(apiClient, "importZhihuAnswers").mockRejectedValue(new Error("未找到该知乎博主"));
    render(<ImportDialog onClose={vi.fn()} onImported={onImported} onShowJobs={vi.fn()} />);

    await user.click(screen.getByRole("tab", { name: "知乎回答" }));
    await user.type(screen.getByLabelText("知乎博主名字"), "不存在的博主");
    await user.click(screen.getByRole("button", { name: "获取最近 20 条回答" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("未找到该知乎博主");
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
    expect(onImported).not.toHaveBeenCalled();
  });

  it("imports a Zhihu answer and queues analysis without claiming video processing", async () => {
    const user = userEvent.setup();
    const onImported = vi.fn();
    const onShowJobs = vi.fn();
    const importZhihu = vi.spyOn(apiClient, "importZhihu").mockResolvedValue({
      id: "zhihu-content-1",
      title: "如何理解流动性",
      canonical_url: "https://www.zhihu.com/question/19550225/answer/16360447",
      availability: "available",
      content_type: "article",
    });
    render(<ImportDialog onClose={vi.fn()} onImported={onImported} onShowJobs={onShowJobs} />);

    await user.click(screen.getByRole("tab", { name: "知乎回答" }));
    await user.click(screen.getByRole("button", { name: "按回答链接导入" }));
    await user.type(screen.getByLabelText("知乎回答链接"), "https://www.zhihu.com/question/19550225/answer/16360447");
    await user.click(screen.getByRole("button", { name: "导入知乎回答" }));

    expect(importZhihu).toHaveBeenCalledWith("https://www.zhihu.com/question/19550225/answer/16360447");
    expect(await screen.findByRole("status")).toHaveTextContent("已导入知乎回答《如何理解流动性》，观点分析任务已排队");
    expect(screen.getByRole("status")).not.toHaveTextContent("下载");
    expect(onImported).toHaveBeenCalledOnce();
    expect(screen.getByLabelText("知乎回答链接")).toHaveValue("");
    await user.click(screen.getByRole("button", { name: "查看任务中心" }));
    expect(onShowJobs).toHaveBeenCalledOnce();
  });

  it("rejects a Zhihu profile in the answer form with a field-level explanation", async () => {
    const user = userEvent.setup();
    const importZhihu = vi.spyOn(apiClient, "importZhihu");
    render(<ImportDialog onClose={vi.fn()} onImported={vi.fn()} onShowJobs={vi.fn()} />);

    await user.click(screen.getByRole("tab", { name: "知乎回答" }));
    await user.click(screen.getByRole("button", { name: "按回答链接导入" }));
    await user.type(screen.getByLabelText("知乎回答链接"), "https://www.zhihu.com/people/macro-observer");
    await user.click(screen.getByRole("button", { name: "导入知乎回答" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("/question/问题ID/answer/回答ID");
    expect(screen.getByLabelText("知乎回答链接")).toHaveAttribute("aria-invalid", "true");
    expect(importZhihu).not.toHaveBeenCalled();
  });

  it("surfaces Zhihu import failures without reporting a queued job", async () => {
    const user = userEvent.setup();
    vi.spyOn(apiClient, "importZhihu").mockRejectedValue(new Error("知乎返回 403，公开回答抓取被拒绝"));
    render(<ImportDialog onClose={vi.fn()} onImported={vi.fn()} onShowJobs={vi.fn()} />);

    await user.click(screen.getByRole("tab", { name: "知乎回答" }));
    await user.click(screen.getByRole("button", { name: "按回答链接导入" }));
    await user.type(screen.getByLabelText("知乎回答链接"), "https://www.zhihu.com/question/19550225/answer/16360447");
    await user.click(screen.getByRole("button", { name: "导入知乎回答" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("知乎返回 403，公开回答抓取被拒绝");
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "查看任务中心" })).not.toBeInTheDocument();
  });
});
