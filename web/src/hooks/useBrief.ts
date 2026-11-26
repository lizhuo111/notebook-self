import { useCallback, useEffect, useState } from "react";

import { apiClient } from "../api/client";
import type { Brief } from "../api/types";

export function useBrief(date: string) {
  const [brief, setBrief] = useState<Brief | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [revision, setRevision] = useState(0);
  const refresh = useCallback(() => setRevision((value) => value + 1), []);

  useEffect(() => {
    let active = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const pause = () => new Promise<void>((resolve) => {
      timer = setTimeout(resolve, 500);
    });

    async function load() {
      setLoading(true);
      setError(null);
      try {
        let current = await apiClient.getBrief(date);
        if (!active) return;
        setBrief(current);
        setLoading(false);
        if (current.status !== "ready") {
          setRefreshing(true);
          let currentJob = await apiClient.refreshBrief(date);
          while (active && (currentJob.status === "queued" || currentJob.status === "running")) {
            await pause();
            if (active) currentJob = await apiClient.getJob(currentJob.id);
          }
          if (!active) return;
          if (currentJob.status === "failed") {
            throw new Error(currentJob.last_error || "简报生成失败，请稍后重试");
          }
          if (currentJob.status !== "succeeded") {
            throw new Error("简报任务返回了未知状态，请在任务中心检查");
          }
          current = await apiClient.getBrief(date);
          if (!active) return;
          setBrief(current);
        }
      } catch (reason) {
        if (active) setError(reason instanceof Error ? reason.message : "简报加载失败");
      } finally {
        if (active) {
          setLoading(false);
          setRefreshing(false);
        }
      }
    }

    void load();
    return () => {
      active = false;
      if (timer !== undefined) clearTimeout(timer);
    };
  }, [date, revision]);

  return { brief, loading, refreshing, error, refresh };
}
