import { useCallback, useEffect, useState } from "react";

import { apiClient } from "./client";
import type { Source } from "./types";

export function useSources() {
  const [sources, setSources] = useState<Source[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [revision, setRevision] = useState(0);
  const reload = useCallback(() => setRevision((value) => value + 1), []);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError(null);
    apiClient.getSources()
      .then((items) => {
        if (!controller.signal.aborted) setSources(items);
      })
      .catch((reason: unknown) => {
        if (!controller.signal.aborted) {
          setError(reason instanceof Error ? reason.message : "来源加载失败");
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [revision]);

  const decrementUnread = useCallback((sourceId: string) => {
    setSources((current) => current.map((item) => item.source_id === sourceId
      ? { ...item, unread_count: Math.max(0, item.unread_count - 1) }
      : item));
  }, []);

  return { sources, loading, error, reload, decrementUnread };
}
