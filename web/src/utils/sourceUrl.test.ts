import { describe, expect, it } from "vitest";

import { validateBloggerUrl, validateZhihuAnswerUrl } from "./sourceUrl";

describe("source URL validation", () => {
  it.each([
    "https://www.zhihu.com/people/macro-observer",
    "https://zhihu.com/org/macro-observer/",
    "https://www.zhihu.com/people/%E5%BC%A0%E4%B8%89?utm_source=test",
    "https://www.youtube.com/@macro",
    "https://www.youtube.com/channel/channel-1",
    "https://space.bilibili.com/123456",
  ])("accepts supported blogger homepage %s", (url) => {
    expect(validateBloggerUrl(url)).toBeNull();
  });

  it.each([
    ["", "请输入博主主页链接"],
    ["not-a-url", "完整有效的博主主页链接"],
    ["javascript:alert(1)", "http:// 或 https://"],
    ["https://www.zhihu.com/question/1/answer/2", "知乎来源仅支持"],
    ["https://www.zhihu.com/people/macro/answers", "知乎来源仅支持"],
    ["https://www.bilibili.com/video/BV1HhnM62ER1", "B 站空间主页"],
    ["https://zhihu.com.evil.test/people/macro", "仅支持 YouTube 频道"],
  ])("rejects invalid blogger URL %s", (url, message) => {
    expect(validateBloggerUrl(url)).toContain(message);
  });

  it.each([
    "https://www.zhihu.com/question/19550225/answer/16360447",
    "https://zhihu.com/question/19550225/answer/16360447/?utm_source=test#answer",
  ])("accepts a canonical Zhihu answer %s", (url) => {
    expect(validateZhihuAnswerUrl(url)).toBeNull();
  });

  it.each([
    ["", "请输入知乎回答链接"],
    ["ftp://www.zhihu.com/question/1/answer/2", "http:// 或 https://"],
    ["https://www.zhihu.com/people/macro", "而不是主页、专栏或列表页"],
    ["https://zhuanlan.zhihu.com/p/123", "而不是主页、专栏或列表页"],
    ["https://www.zhihu.com/question/1/answer/not-a-number", "/question/问题ID/answer/回答ID"],
    ["https://example.com/question/1/answer/2", "仅支持知乎回答页链接"],
  ])("rejects invalid Zhihu answer URL %s", (url, message) => {
    expect(validateZhihuAnswerUrl(url)).toContain(message);
  });
});
