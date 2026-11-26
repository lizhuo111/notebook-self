export function workspacePath(sourceId?: string, contentId?: string): string {
  const base = sourceId
    ? `/timeline/sources/${encodeURIComponent(sourceId)}`
    : "/timeline/all";
  return contentId ? `${base}/content/${encodeURIComponent(contentId)}` : base;
}
