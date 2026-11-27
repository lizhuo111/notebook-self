const platformNames: Record<string, string> = {
  youtube: "YouTube",
  bilibili: "B 站",
  wechat: "公众号",
  zhihu: "知乎",
  local: "本地",
};

const contentTypeNames: Record<string, string> = {
  video: "视频",
  article: "文章",
};

export function platformName(platform: string) {
  return platformNames[platform] ?? platform;
}

export function contentTypeName(contentType: string) {
  return contentTypeNames[contentType] ?? contentType;
}
