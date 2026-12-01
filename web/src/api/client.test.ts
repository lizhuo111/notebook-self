import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError, apiClient } from "./client";
import { clearBackendConnection, saveBackendConnection } from "./runtime";

describe("apiClient", () => {
  beforeEach(() => clearBackendConnection());

  it("decodes typed responses and encodes content filters", async () => {
    const fetcher = vi.fn(async (_input: RequestInfo | URL, _init?: RequestInit) =>
      new Response(JSON.stringify([]), { status: 200 }));
    vi.stubGlobal("fetch", fetcher);

    await expect(apiClient.getSources()).resolves.toEqual([]);
    await apiClient.listContents({ sourceId: "source 1", q: "财政 & 流动性", contentType: "article" });

    expect(fetcher).toHaveBeenNthCalledWith(1, "/api/v1/sources", expect.objectContaining({
      credentials: "same-origin",
    }));
    expect(String(fetcher.mock.calls[1][0])).toBe(
      "/api/v1/contents?source_id=source+1&q=%E8%B4%A2%E6%94%BF+%26+%E6%B5%81%E5%8A%A8%E6%80%A7&content_type=article",
    );
  });

  it("uses the backend comparison endpoint and the video import response contract", async () => {
    const fetcher = vi.fn(async (_input: RequestInfo | URL, _init?: RequestInit) =>
      new Response(JSON.stringify(null), { status: 200 }));
    vi.stubGlobal("fetch", fetcher);

    await apiClient.getComparison("viewpoint/1");
    await apiClient.importVideo("https://video.test/watch/1");

    expect(String(fetcher.mock.calls[0][0])).toBe("/api/v1/viewpoints/viewpoint%2F1/comparison");
    expect(String(fetcher.mock.calls[1][0])).toBe("/api/v1/imports/video");
    expect(fetcher.mock.calls[1][1]?.body).toBe(JSON.stringify({ url: "https://video.test/watch/1" }));
  });

  it("sends the selected source lookback range", async () => {
    const fetcher = vi.fn(async () => new Response(JSON.stringify({}), { status: 201 }));
    vi.stubGlobal("fetch", fetcher);

    await apiClient.subscribeSource("https://space.bilibili.com/14804670", "默认", 7);

    expect(fetcher).toHaveBeenCalledWith("/api/v1/sources", expect.objectContaining({
      method: "POST",
      body: JSON.stringify({
        url: "https://space.bilibili.com/14804670", group_name: "默认", lookback_days: 7,
      }),
    }));
  });

  it("posts a Zhihu answer URL and decodes the article import response", async () => {
    const imported = {
      id: "content-zhihu",
      title: "知乎回答",
      canonical_url: "https://www.zhihu.com/question/19550225/answer/16360447",
      availability: "available",
      content_type: "article",
    };
    const fetcher = vi.fn(async () => new Response(JSON.stringify(imported), { status: 200 }));
    vi.stubGlobal("fetch", fetcher);

    await expect(apiClient.importZhihu(imported.canonical_url)).resolves.toEqual(imported);
    expect(fetcher).toHaveBeenCalledWith("/api/v1/imports/zhihu", expect.objectContaining({
      method: "POST",
      headers: expect.objectContaining({ "Content-Type": "application/json" }),
      body: JSON.stringify({ url: imported.canonical_url }),
    }));
  });

  it("requests the latest 20 answers by Zhihu blogger name", async () => {
    const result = {
      source: {
        source_id: "source-zhihu",
        name: "刘看山",
        canonical_url: "https://www.zhihu.com/people/liu-kan-shan",
      },
      items: [],
      errors: [],
    };
    const fetcher = vi.fn(async () => new Response(JSON.stringify(result), { status: 200 }));
    vi.stubGlobal("fetch", fetcher);

    await expect(apiClient.importZhihuAnswers("刘看山")).resolves.toEqual(result);
    expect(fetcher).toHaveBeenCalledWith("/api/v1/imports/zhihu/answers", expect.objectContaining({
      method: "POST",
      headers: expect.objectContaining({ "Content-Type": "application/json" }),
      body: JSON.stringify({ name: "刘看山", limit: 20 }),
    }));
  });

  it("sends only explicit ASR provider overrides", async () => {
    const fetcher = vi.fn(async (_input: RequestInfo | URL, _init?: RequestInit) =>
      new Response(JSON.stringify(null), { status: 200 }));
    vi.stubGlobal("fetch", fetcher);

    await apiClient.importVideo("https://video.test/watch/1", "local");
    await apiClient.importVideo("https://video.test/watch/2", "openai");

    expect(fetcher.mock.calls[0][1]?.body).toBe(JSON.stringify({
      url: "https://video.test/watch/1", asr_provider: "local",
    }));
    expect(fetcher.mock.calls[1][1]?.body).toBe(JSON.stringify({
      url: "https://video.test/watch/2", asr_provider: "openai",
    }));
  });

  it("reads the existing setup endpoint", async () => {
    const fetcher = vi.fn(async () => new Response(JSON.stringify({ status: "ready" }), { status: 200 }));
    vi.stubGlobal("fetch", fetcher);

    await expect(apiClient.getSetup()).resolves.toEqual({ status: "ready" });
    expect(fetcher).toHaveBeenCalledWith("/api/v1/setup", expect.objectContaining({ credentials: "same-origin" }));
  });

  it("uses the one-time platform login endpoints without accepting cookie input", async () => {
    const fetcher = vi.fn(async (_input: RequestInfo | URL, _init?: RequestInit) =>
      new Response(JSON.stringify({}), { status: 200 }));
    vi.stubGlobal("fetch", fetcher);

    await apiClient.listPlatformAuth();
    await apiClient.startPlatformLogin("zhihu");
    await apiClient.finishPlatformLogin("zhihu");
    await apiClient.clearPlatformSession("zhihu");

    expect(fetcher.mock.calls.map(([path, init]) => [path, init?.method ?? "GET"])).toEqual([
      ["/api/v1/auth/platforms", "GET"],
      ["/api/v1/auth/platforms/zhihu/login", "POST"],
      ["/api/v1/auth/platforms/zhihu/login/complete", "POST"],
      ["/api/v1/auth/platforms/zhihu/session", "DELETE"],
    ]);
    expect(fetcher.mock.calls.every(([, init]) => !String(init?.body).includes("cookie"))).toBe(true);
  });

  it("uses the configured mobile backend and sends its token on every API request", async () => {
    const fetcher = vi.fn(async () => new Response(JSON.stringify({ status: "ok", workers: {} }), { status: 200 }));
    vi.stubGlobal("fetch", fetcher);
    saveBackendConnection({ baseUrl: "http://192.168.1.10:8765", accessToken: "synthetic-token" });

    await apiClient.getHealth();

    expect(fetcher).toHaveBeenCalledWith("http://192.168.1.10:8765/api/v1/health", expect.objectContaining({
      headers: expect.objectContaining({ "X-Notebook-Token": "synthetic-token" }),
    }));
  });

  it("tests an explicit candidate connection without mutating persisted storage", async () => {
    const fetcher = vi.fn(async () => new Response(JSON.stringify({ status: "ok", workers: {} }), { status: 200 }));
    vi.stubGlobal("fetch", fetcher);
    saveBackendConnection({ baseUrl: "http://192.168.1.10:8765", accessToken: "saved-token" });

    await apiClient.getHealth({ baseUrl: "http://192.168.1.20:8765", accessToken: "candidate-token" });

    expect(fetcher).toHaveBeenCalledWith("http://192.168.1.20:8765/api/v1/health", expect.objectContaining({
      headers: expect.objectContaining({ "X-Notebook-Token": "candidate-token" }),
    }));
    await apiClient.getHealth();
    expect(fetcher).toHaveBeenLastCalledWith("http://192.168.1.10:8765/api/v1/health", expect.objectContaining({
      headers: expect.objectContaining({ "X-Notebook-Token": "saved-token" }),
    }));
  });

  it("surfaces server errors without rendering untrusted content as HTML", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(
      JSON.stringify({ detail: "<strong>来源不可用</strong>" }),
      { status: 400, headers: { "Content-Type": "application/json" } },
    )));

    const request = apiClient.getSources();

    await expect(request).rejects.toEqual(new ApiError("<strong>来源不可用</strong>", 400));
  });

  it("uses the existing health endpoint for service status", async () => {
    const fetcher = vi.fn(async () => new Response(JSON.stringify({ status: "ok", workers: {} }), { status: 200 }));
    vi.stubGlobal("fetch", fetcher);

    await expect(apiClient.getHealth()).resolves.toEqual({ status: "ok", workers: {} });
    expect(fetcher).toHaveBeenCalledWith("/api/v1/health", expect.objectContaining({ credentials: "same-origin" }));
  });

  it("calls research topics, timeline, synthesis, pool, and assignment endpoints", async () => {
    const fetcher = vi.fn(async (_input: RequestInfo | URL, _init?: RequestInit) =>
      new Response(JSON.stringify({}), { status: 200 }));
    vi.stubGlobal("fetch", fetcher);

    await apiClient.listResearchTopics();
    await apiClient.createResearchTopic({ name: "A股流动性", description: "两融" });
    await apiClient.getResearchTopicTimeline("t-1", { month: "2026-11", onlyPredictions: true });
    await apiClient.synthesizeResearchTopic("t-1", true);
    await apiClient.listPoolVideos({ assignment: "unassigned", q: "短剧" });
    await apiClient.assignContentTopic("c-1", "t-1");
    await apiClient.unassignViewpointTopic("vp-1", "t-1");

    expect(fetcher.mock.calls.map(([path, init]) => [String(path), init?.method ?? "GET"])).toEqual([
      ["/api/v1/research-topics", "GET"],
      ["/api/v1/research-topics", "POST"],
      ["/api/v1/research-topics/t-1/timeline?month=2026-11&only_predictions=true", "GET"],
      ["/api/v1/research-topics/t-1/synthesize", "POST"],
      ["/api/v1/pool/videos?assignment=unassigned&q=%E7%9F%AD%E5%89%A7", "GET"],
      ["/api/v1/contents/c-1/research-topics/t-1", "PUT"],
      ["/api/v1/viewpoints/vp-1/research-topics/t-1", "DELETE"],
    ]);
  });

  it("reports malformed success responses as a readable failure", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response("not-json", { status: 200 })));

    await expect(apiClient.getSources()).rejects.toThrow("服务返回了无法读取的响应");
  });
});
