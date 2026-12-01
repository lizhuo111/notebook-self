import { useCallback, useEffect, useState } from "react";

import { apiClient } from "../api/client";
import type { ResearchTopic } from "../api/types";

export function useResearchTopics() {
  const [topics, setTopics] = useState<ResearchTopic[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [revision, setRevision] = useState(0);

  const reload = useCallback(() => setRevision((v) => v + 1), []);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError(null);
    apiClient.listResearchTopics()
      .then((items) => {
        if (active) setTopics(items);
      })
      .catch((reason: unknown) => {
        if (active) setError(reason instanceof Error ? reason.message : "议题加载失败");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => { active = false; };
  }, [revision]);

  return { topics, loading, error, reload };
}
