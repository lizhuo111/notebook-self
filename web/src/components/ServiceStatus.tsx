import { useEffect, useState } from "react";

import { apiClient } from "../api/client";
import type { HealthResponse } from "../api/types";

const HEALTH_POLL_INTERVAL = 30_000;

function statusDetails(health: HealthResponse | null, failed: boolean) {
  if (failed) return "无法连接 /api/v1/health，请确认后端服务已启动。点击重新检查。";
  if (!health) return "正在检查 API 服务与后台工作进程。";
  const workers = Object.entries(health.workers);
  if (workers.length === 0) return "API 服务可用；尚未报告后台工作进程状态。点击重新检查。";
  const running = workers.filter(([, worker]) => worker.running).length;
  const errors = workers.flatMap(([name, worker]) => worker.last_error ? [`${name}：${worker.last_error}`] : []);
  return [
    `API 服务可用；${running}/${workers.length} 个后台工作进程运行中。`,
    ...errors,
    "点击重新检查。",
  ].join(" ");
}

export function ServiceStatus() {
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [failed, setFailed] = useState(false);
  const [checking, setChecking] = useState(true);
  const [revision, setRevision] = useState(0);

  useEffect(() => {
    let active = true;
    let inFlight = false;

    async function check() {
      if (inFlight) return;
      inFlight = true;
      if (active) setChecking(true);
      try {
        const result = await apiClient.getHealth();
        if (active) {
          setHealth(result);
          setFailed(false);
        }
      } catch {
        if (active) {
          setHealth(null);
          setFailed(true);
        }
      } finally {
        inFlight = false;
        if (active) setChecking(false);
      }
    }

    void check();
    const interval = window.setInterval(() => void check(), HEALTH_POLL_INTERVAL);
    return () => {
      active = false;
      window.clearInterval(interval);
    };
  }, [revision]);

  const workers = Object.values(health?.workers ?? {});
  const workersHealthy = workers.every((worker) => worker.running && (worker.healthy ?? !worker.last_error));
  const healthy = !failed && health?.status === "ok" && workersHealthy;
  const label = checking && !health && !failed
    ? "检查服务"
    : failed
      ? "服务不可用"
      : healthy
        ? "服务正常"
        : "服务需检查";
  const tone = failed ? "offline" : healthy ? "online" : "warning";

  return (
    <span className="service-status-wrap">
      <button
        type="button"
        className={`service-status service-${tone}`}
        onClick={() => setRevision((value) => value + 1)}
        disabled={checking}
        aria-busy={checking}
        aria-label={`${label}，点击重新检查`}
        title={statusDetails(health, failed)}
      >
        <span className="status-dot" aria-hidden="true" />
        {label}
      </button>
      <span className="sr-only" role="status">服务状态：{label}</span>
    </span>
  );
}
