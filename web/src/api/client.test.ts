import { describe, expect, it, vi } from "vitest";

import { ApiError, apiClient } from "./client";

describe("apiClient", () => {
  it("decodes typed responses and encodes content filters", async () => {
    const fetcher = vi.fn(async (_input: RequestInfo | URL, _init?: RequestInit) =>
      new Response(JSON.stringify([]), { status: 200 }));
    vi.stubGlobal("fetch", fetcher);

    await expect(apiClient.getSources()).resolves.toEqual([]);
    await apiClient.listContents({ sourceId: "source 1", q: "财政 & 流动性" });

    expect(fetcher).toHaveBeenNthCalledWith(1, "/api/v1/sources", expect.objectContaining({
      credentials: "same-origin",
    }));
    expect(String(fetcher.mock.calls[1][0])).toBe(
      "/api/v1/contents?source_id=source+1&q=%E8%B4%A2%E6%94%BF+%26+%E6%B5%81%E5%8A%A8%E6%80%A7",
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

  it("surfaces server errors without rendering untrusted content as HTML", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(
      JSON.stringify({ detail: "<strong>来源不可用</strong>" }),
      { status: 400, headers: { "Content-Type": "application/json" } },
    )));

    const request = apiClient.getSources();

    await expect(request).rejects.toEqual(new ApiError("<strong>来源不可用</strong>", 400));
  });

  it("reports malformed success responses as a readable failure", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response("not-json", { status: 200 })));

    await expect(apiClient.getSources()).rejects.toThrow("服务返回了无法读取的响应");
  });
});
