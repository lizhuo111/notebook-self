import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { apiClient } from "../api/client";
import { job, source } from "../test/fixtures";
import { SourceManager } from "./SourceManager";

describe("SourceManager", () => {
  it("adds a blogger homepage and reports the queued discovery job", async () => {
    const user = userEvent.setup();
    const subscribe = vi.spyOn(apiClient, "subscribeSource").mockResolvedValue({
      source_id: "source-2", subscription_id: "subscription-2", discovery_job_id: "job-2",
    });
    render(<SourceManager sources={[]} onClose={vi.fn()} onChanged={vi.fn()} />);

    await user.type(screen.getByLabelText("博主主页链接"), "https://youtube.com/@macro");
    await user.clear(screen.getByLabelText("分组"));
    await user.type(screen.getByLabelText("分组"), "宏观");
    await user.click(screen.getByRole("button", { name: "关注博主" }));

    expect(subscribe).toHaveBeenCalledWith("https://youtube.com/@macro", "宏观", 7);
    expect(await screen.findByRole("status")).toHaveTextContent("发现任务已排队");
  });

  it("sends the selected discovery range and does not claim downloads have completed", async () => {
    const user = userEvent.setup();
    const subscribe = vi.spyOn(apiClient, "subscribeSource").mockResolvedValue({
      source_id: "source-3", subscription_id: "subscription-3", discovery_job_id: "job-3",
    });
    render(<SourceManager sources={[]} onClose={vi.fn()} onChanged={vi.fn()} />);

    await user.type(screen.getByLabelText("博主主页链接"), "https://space.bilibili.com/14804670");
    await user.selectOptions(screen.getByLabelText("回溯范围"), "30");
    await user.click(screen.getByRole("button", { name: "关注博主" }));

    expect(subscribe).toHaveBeenCalledWith("https://space.bilibili.com/14804670", "默认", 30);
    expect(await screen.findByRole("status")).toHaveTextContent("最近 30 天内容的发现任务已排队");
    expect(screen.getByRole("status")).not.toHaveTextContent("下载完成");
  });

  it("edits, stops and manually syncs an existing subscription", async () => {
    const user = userEvent.setup();
    const update = vi.spyOn(apiClient, "updateSubscription").mockResolvedValue(source);
    const sync = vi.spyOn(apiClient, "syncSubscription").mockResolvedValue(job);
    const changed = vi.fn();
    render(<SourceManager sources={[source]} onClose={vi.fn()} onChanged={changed} />);

    await user.type(screen.getByLabelText("显示名称"), "宏观笔记");
    await user.click(screen.getByLabelText("启用 宏观观察站"));
    await user.click(screen.getByRole("button", { name: "保存 宏观观察站" }));
    expect(update).toHaveBeenCalledWith("subscription-1", {
      alias: "宏观笔记", group_name: "宏观", enabled: false,
    });

    await user.click(screen.getByRole("button", { name: "同步 宏观观察站" }));
    expect(sync).toHaveBeenCalledWith("subscription-1");
    expect(await screen.findByRole("status")).toHaveTextContent("同步任务已排队");
    expect(changed).toHaveBeenCalled();
  });

  it("does not render a homepage link for a non-http source URL", () => {
    render(<SourceManager
      sources={[{ ...source, canonical_url: "javascript:alert(1)" }]}
      onClose={vi.fn()}
      onChanged={vi.fn()}
    />);

    expect(screen.queryByRole("link", { name: "打开博主主页" })).not.toBeInTheDocument();
  });

  it("accepts a Zhihu org homepage and explains the supported source formats", async () => {
    const user = userEvent.setup();
    const subscribe = vi.spyOn(apiClient, "subscribeSource").mockResolvedValue({
      source_id: "source-zhihu", subscription_id: "subscription-zhihu", discovery_job_id: "job-zhihu",
    });
    render(<SourceManager sources={[]} onClose={vi.fn()} onChanged={vi.fn()} />);

    expect(screen.getByText(/支持 YouTube 频道、B 站空间，以及知乎 people\/org 主页/)).toBeInTheDocument();
    await user.type(screen.getByLabelText("博主主页链接"), "https://www.zhihu.com/org/macro-observer");
    await user.click(screen.getByRole("button", { name: "关注博主" }));

    expect(subscribe).toHaveBeenCalledWith("https://www.zhihu.com/org/macro-observer", "默认", 7);
    expect(await screen.findByRole("status")).toHaveTextContent("发现任务已排队");
  });

  it("rejects a Zhihu answer in the blogger form before subscribing", async () => {
    const user = userEvent.setup();
    const subscribe = vi.spyOn(apiClient, "subscribeSource");
    render(<SourceManager sources={[]} onClose={vi.fn()} onChanged={vi.fn()} />);

    await user.type(screen.getByLabelText("博主主页链接"), "https://www.zhihu.com/question/19550225/answer/16360447");
    await user.click(screen.getByRole("button", { name: "关注博主" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("知乎来源仅支持 /people/… 或 /org/… 博主主页");
    expect(screen.getByLabelText("博主主页链接")).toHaveAttribute("aria-invalid", "true");
    expect(subscribe).not.toHaveBeenCalled();
  });

  it("hides sync for non-syncable archive sources and skips unsubscribed imported sources", () => {
    render(
      <SourceManager
        sources={[
          { ...source, source_id: "legacy-1", subscription_id: "sub-legacy", platform: "legacy", name: "历史导入", syncable: false, subscribed: true },
          { ...source, source_id: "imp-1", subscription_id: null, platform: "wechat", name: "单篇公众号", syncable: false, subscribed: false },
        ]}
        onClose={vi.fn()}
        onChanged={vi.fn()}
      />,
    );

    expect(screen.getAllByText("历史导入").length).toBeGreaterThanOrEqual(1);
    expect(screen.queryByRole("button", { name: "同步 历史导入" })).not.toBeInTheDocument();
    expect(screen.getByText(/不支持自动同步/)).toBeInTheDocument();
    expect(screen.queryByText("单篇公众号")).not.toBeInTheDocument();
  });

  it("organizes sources hierarchically by group and only shows detail for the clicked source", async () => {
    const user = userEvent.setup();
    const secondSource = {
      ...source,
      source_id: "source-2",
      subscription_id: "subscription-2",
      platform: "bilibili",
      name: "暴风影音",
      alias: null,
      group_name: "产业",
      enabled: false,
      last_error: "上次同步超时",
    };

    render(
      <SourceManager
        sources={[source, secondSource]}
        initialMode="manage"
        onClose={vi.fn()}
        onChanged={vi.fn()}
      />,
    );

    // Only the first selected source's edit form is visible initially, not a wall of forms.
    expect(screen.getByRole("button", { name: "保存 宏观观察站" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "保存 暴风影音" })).not.toBeInTheDocument();

    // Clicking the second source in the left group tree switches the right detail pane.
    await user.click(screen.getByRole("button", { name: /暴风影音/ }));
    expect(screen.getByRole("button", { name: "保存 暴风影音" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "保存 宏观观察站" })).not.toBeInTheDocument();
    expect(screen.getByText("上次同步超时")).toBeInTheDocument();

    // Clicking "+ 关注新博主" switches the right pane to the add form.
    await user.click(screen.getByRole("button", { name: "+ 关注新博主" }));
    expect(screen.getByLabelText("博主主页链接")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "保存 暴风影音" })).not.toBeInTheDocument();

    // Collapsing a group hides its children cleanly.
    await user.click(screen.getByRole("button", { name: /产业/, expanded: true }));
    expect(screen.queryByRole("button", { name: /暴风影音/ })).not.toBeInTheDocument();
  });
});
