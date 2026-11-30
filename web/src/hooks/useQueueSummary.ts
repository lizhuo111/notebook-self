import { useCallback, useEffect, useRef, useState } from "react";

import { apiClient } from "../api/client";
import { appEvents } from "../api/events";
import type { QueueSummary } from "../api/types";

const ACTIVE_POLL_MS = 4_000;
const IDLE_POLL_MS = 20_000;

function isValidQueueSummary(value: unknown): value is QueueSummary {
  if (!value || typeof value !== "object") return false;
  const candidate = value as Record<string, unknown>;
  return (
    typeof candidate.active === "number"
    && typeof candidate.running === "number"
    && typeof candidate.queued === "number"
  );
}

export function useQueueSummary() {
  const [summary, setSummary] = useState<QueueSummary | null>(null);
  const [revision, setRevision] = useState(0);
  const previousActiveRef = useRef<number | null>(null);
  const reload = useCallback(() => setRevision((value) => value + 1), []);

  useEffect(() => {
    let mounted = true;
    let inFlight = false;

    async function load() {
      if (inFlight || typeof apiClient.getQueueSummary !== "function") return;
      inFlight = true;
      try {
        const result = await apiClient.getQueueSummary();
        if (!mounted || !isValidQueueSummary(result)) return;
        const prev = previousActiveRef.current;
        if (prev !== null && result.active < prev) {
          appEvents.emit("jobs-settled", { completedCount: prev - result.active });
        }
        previousActiveRef.current = result.active;
        setSummary(result);
      } catch {
        // Silent background polling; ignore transient network errors.
      } finally {
        inFlight = false;
      }
    }

    void load();
    const delay = (summary?.active ?? 0) > 0 ? ACTIVE_POLL_MS : IDLE_POLL_MS;
    const timer = window.setInterval(() => {
      if (document.visibilityState === "visible") void load();
    }, delay);
    const onVisible = () => {
      if (document.visibilityState === "visible") void load();
    };
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      mounted = false;
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [revision, summary?.active]);

  return {
    summary,
    reload,
  };
}
