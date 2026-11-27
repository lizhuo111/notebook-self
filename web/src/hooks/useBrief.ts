import { useCallback, useEffect, useRef, useState } from "react";

import { apiClient } from "../api/client";
import { appEvents } from "../api/events";
import type { Brief, Job } from "../api/types";

const POLL_DELAYS_MS = [500, 500, 500, 500, 1500, 1500, 1500, 1500, 1500, 1500, 3000];
const MAX_POLL_ATTEMPTS = 25;

function isRetryBackoff(job: Job): boolean {
  return job.status === "queued" && job.attempt > 0 && Boolean(job.last_error || job.last_failed_at);
}

export function useBrief(date: string) {
  const [brief, setBrief] = useState<Brief | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [revision, setRevision] = useState(0);
  const forceRefreshRef = useRef(false);
  const readOnlySyncRef = useRef(false);
  const refresh = useCallback(() => {
    forceRefreshRef.current = true;
    readOnlySyncRef.current = false;
    setRevision((value) => value + 1);
  }, []);
  const sync = useCallback(() => {
    readOnlySyncRef.current = true;
    forceRefreshRef.current = false;
    setRevision((value) => value + 1);
  }, []);

  useEffect(() => appEvents.on("brief-invalidated", sync), [sync]);

  useEffect(() => {
    let active = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const forceRefresh = forceRefreshRef.current;
    const readOnlySync = readOnlySyncRef.current;
    forceRefreshRef.current = false;
    readOnlySyncRef.current = false;
    const pause = (ms: number) => new Promise<void>((resolve) => {
      timer = setTimeout(resolve, ms);
    });

    async function load() {
      if (!forceRefresh && !readOnlySync) setLoading(true);
      setError(null);
      try {
        let shouldRefresh = forceRefresh;
        if (!forceRefresh) {
          const current = await apiClient.getBrief(date);
          if (!active) return;
          setBrief(current);
          setLoading(false);
          shouldRefresh = !readOnlySync && current.status !== "ready";
        }
        if (shouldRefresh) {
          setRefreshing(true);
          let currentJob = await apiClient.refreshBrief(date);
          let polls = 0;
          while (active && (currentJob.status === "queued" || currentJob.status === "running")) {
            if (isRetryBackoff(currentJob)) {
              const detail = currentJob.last_error ? `：${currentJob.last_error}` : "，请在任务中心查看详情";
              throw new Error(`简报生成暂时失败（第 ${currentJob.attempt} 次尝试），后台将自动重试${detail}`);
            }
            if (polls >= MAX_POLL_ATTEMPTS) {
              throw new Error("简报仍在后台生成中，可稍后刷新或在任务中心查看进度");
            }
            const delay = POLL_DELAYS_MS[Math.min(polls, POLL_DELAYS_MS.length - 1)];
            polls += 1;
            await pause(delay);
            if (active) currentJob = await apiClient.getJob(currentJob.id);
          }
          if (!active) return;
          if (currentJob.status === "failed") {
            throw new Error(currentJob.last_error || "简报生成失败，请稍后重试");
          }
          if (currentJob.status !== "succeeded") {
            throw new Error("简报任务返回了未知状态，请在任务中心检查");
          }
          const updated = await apiClient.getBrief(date);
          if (!active) return;
          setBrief(updated);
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

  return { brief, loading, refreshing, error, refresh, sync };
}
