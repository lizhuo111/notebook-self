import { useCallback, useEffect, useState } from "react";

import { apiClient } from "../api/client";
import type { Content } from "../api/types";

export function useContents(sourceId?: string) {
  const [items, setItems] = useState<Content[]>([]);
  const [query, setQuery] = useState("");
  const [contentType, setContentType] = useState("");
  const [nextCursor, setNextCursor] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [revision, setRevision] = useState(0);
  const reload = useCallback(() => setRevision((value) => value + 1), []);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError(null);
    setItems([]);
    setNextCursor(null);
    apiClient.listContents({
      sourceId,
      q: query || undefined,
      ...(contentType ? { contentType } : {}),
    })
      .then((page) => {
        if (!active) return;
        setItems(page.items);
        setNextCursor(page.next_cursor);
      })
      .catch((reason: unknown) => {
        if (active) setError(reason instanceof Error ? reason.message : "内容加载失败");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => { active = false; };
  }, [sourceId, query, contentType, revision]);

  const onLoadMore = useCallback(async () => {
    if (!nextCursor || loadingMore) return;
    setLoadingMore(true);
    setError(null);
    try {
      const page = await apiClient.listContents({
        sourceId,
        q: query || undefined,
        ...(contentType ? { contentType } : {}),
        cursor: nextCursor,
      });
      setItems((current) => {
        const known = new Set(current.map((item) => item.id));
        return [...current, ...page.items.filter((item) => !known.has(item.id))];
      });
      setNextCursor(page.next_cursor);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "更多内容加载失败");
    } finally {
      setLoadingMore(false);
    }
  }, [sourceId, query, contentType, nextCursor, loadingMore]);

  return {
    items,
    nextCursor,
    loading,
    loadingMore,
    error,
    contentType,
    onContentType: setContentType,
    onSearch: setQuery,
    onLoadMore,
    reload,
  };
}
