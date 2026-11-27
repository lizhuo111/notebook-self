function matchesHost(hostname: string, domain: string) {
  return hostname === domain || hostname.endsWith(`.${domain}`);
}

function parseHttpUrl(value: string) {
  try {
    const url = new URL(value.trim());
    return url.protocol === "https:" || url.protocol === "http:" ? url : null;
  } catch {
    return null;
  }
}

export function validateBloggerUrl(value: string): string | null {
  if (!value.trim()) return "请输入博主主页链接";
  const url = parseHttpUrl(value);
  if (!url) return "请输入完整有效的博主主页链接，并以 http:// 或 https:// 开头";

  const hostname = url.hostname.toLowerCase();
  if (matchesHost(hostname, "zhihu.com")) {
    return /^\/(?:people|org)\/[^/]+\/?$/.test(url.pathname)
      ? null
      : "知乎来源仅支持 /people/… 或 /org/… 博主主页，不支持回答、文章或列表页";
  }
  if (matchesHost(hostname, "youtube.com")) {
    return /^\/(?:@[^/]+|(?:channel|c|user)\/[^/]+)\/?$/.test(url.pathname)
      ? null
      : "请输入 YouTube 频道主页（/@…、/channel/…、/c/… 或 /user/…）";
  }
  if (matchesHost(hostname, "bilibili.com")) {
    return hostname === "space.bilibili.com" && /^\/\d+\/?$/.test(url.pathname)
      ? null
      : "请输入 B 站空间主页（https://space.bilibili.com/用户ID）";
  }
  return "仅支持 YouTube 频道、B 站空间或知乎 people/org 博主主页";
}

export function validateZhihuAnswerUrl(value: string): string | null {
  if (!value.trim()) return "请输入知乎回答链接";
  const url = parseHttpUrl(value);
  if (!url) return "请输入完整有效的知乎回答链接，并以 http:// 或 https:// 开头";
  if (!matchesHost(url.hostname.toLowerCase(), "zhihu.com")) {
    return "仅支持知乎回答页链接，不支持其他网站";
  }
  return /^\/question\/\d+\/answer\/\d+\/?$/.test(url.pathname)
    ? null
    : "请输入知乎回答页链接（/question/问题ID/answer/回答ID），而不是主页、专栏或列表页";
}
