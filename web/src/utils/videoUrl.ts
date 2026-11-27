function matchesHost(hostname: string, domain: string) {
  return hostname === domain || hostname.endsWith(`.${domain}`);
}

export function validateVideoUrl(value: string): string | null {
  const input = value.trim();
  if (!input) return "请输入视频链接";

  let url: URL;
  try {
    url = new URL(input);
  } catch {
    return "请输入完整有效的视频链接，例如 https://www.bilibili.com/video/BV…";
  }

  if (url.protocol !== "https:" && url.protocol !== "http:") {
    return "视频链接必须以 http:// 或 https:// 开头";
  }

  const hostname = url.hostname.toLowerCase();
  const isBilibili = matchesHost(hostname, "bilibili.com");
  const isBilibiliShortLink = matchesHost(hostname, "b23.tv");
  const isYoutube = matchesHost(hostname, "youtube.com");
  const isYoutubeShortLink = matchesHost(hostname, "youtu.be");

  if (!isBilibili && !isBilibiliShortLink && !isYoutube && !isYoutubeShortLink) {
    return "仅支持 YouTube 或 B 站的视频链接";
  }
  if ((isBilibiliShortLink || isYoutubeShortLink) && url.pathname === "/") {
    return "短链缺少视频标识，请粘贴完整的分享链接";
  }
  if (isBilibili && !/^\/video\/(?:BV[0-9a-z]+|av\d+)/i.test(url.pathname)) {
    return "请输入 B 站视频页链接（/video/BV… 或 /video/av…），而不是主页或列表页";
  }
  if (isYoutube) {
    const isWatchPage = url.pathname === "/watch" && Boolean(url.searchParams.get("v"));
    const isVideoPath = /^\/(?:shorts|live|embed)\/[^/]+/.test(url.pathname);
    if (!isWatchPage && !isVideoPath) {
      return "请输入 YouTube 视频页或 youtu.be 短链，而不是频道或播放列表";
    }
  }
  return null;
}
