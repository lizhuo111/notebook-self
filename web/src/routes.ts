export function topicsPath(topicId?: string, contentId?: string, viewpointId?: string): string {
  const base = topicId === "pool"
    ? "/topics/pool"
    : topicId
      ? `/topics/${encodeURIComponent(topicId)}`
      : "/topics";
  const params = new URLSearchParams();
  if (contentId) params.set("content", contentId);
  if (viewpointId) params.set("viewpoint", viewpointId);
  const query = params.toString();
  return query ? `${base}?${query}` : base;
}

export function bloggersPath(sourceId?: string, contentId?: string, viewpointId?: string): string {
  const base = sourceId
    ? `/bloggers/${encodeURIComponent(sourceId)}`
    : "/bloggers";
  const params = new URLSearchParams();
  if (contentId) params.set("content", contentId);
  if (viewpointId) params.set("viewpoint", viewpointId);
  const query = params.toString();
  return query ? `${base}?${query}` : base;
}

export function workspacePath(sourceId?: string, contentId?: string): string {
  return sourceId ? bloggersPath(sourceId, contentId) : topicsPath(undefined, contentId);
}
