import { useCallback, useEffect, useState } from "react";

import { apiClient } from "../api/client";
import type { Job } from "../api/types";

const statusLabels: Record<Job["status"], string> = {
  queued: "等待处理",
  running: "正在处理",
  failed: "处理失败",
  succeeded: "已完成",
};

export function JobCenter() {
  const [jobs, setJobs] = useState<Job[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [retrying, setRetrying] = useState<string | null>(null);
  const [revision, setRevision] = useState(0);
  const reload = useCallback(() => setRevision((value) => value + 1), []);

  useEffect(() => {
    let active = true;
    setLoading(true);
    apiClient.listJobs()
      .then((items) => {
        if (active) {
          setJobs(items);
          setError(null);
        }
      })
      .catch((reason: unknown) => { if (active) setError(reason instanceof Error ? reason.message : "任务加载失败"); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [revision]);

  async function retry(jobId: string) {
    setRetrying(jobId);
    setError(null);
    try {
      await apiClient.retryJob(jobId);
      reload();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "重试失败，请稍后再试");
    } finally {
      setRetrying(null);
    }
  }

  return (
    <section className="job-center" aria-label="处理任务">
      <div className="pane-heading">
        <div><p className="eyebrow">后台处理</p><h2>任务中心</h2></div>
        <button type="button" className="secondary-button" onClick={reload} disabled={loading}>重新加载任务</button>
      </div>
      {loading && <p role="status" className="state-message">正在读取任务…</p>}
      {error && <p role="alert" className="error-message">{error}</p>}
      {!loading && !error && jobs.length === 0 && <p className="state-message">暂无处理任务。</p>}
      <div className="job-list">
        {jobs.map((job) => (
          <article className="job-item" key={job.id}>
            <div className="job-heading"><h3>{job.kind}</h3><span className={`tag job-${job.status}`}>{statusLabels[job.status]}</span></div>
            <p className="muted">第 {job.attempt} 次尝试 · {new Date(job.updated_at).toLocaleString("zh-CN")}</p>
            {job.last_error && <p className="error-message">{job.last_error}</p>}
            {job.status === "failed" && (
              <button type="button" className="secondary-button" onClick={() => retry(job.id)} disabled={retrying === job.id}>
                {retrying === job.id ? "正在重试…" : "重试任务"}
              </button>
            )}
          </article>
        ))}
      </div>
      <p className="form-note">刷新页面不会取消任务；任务在后台工作进程启动后执行。</p>
    </section>
  );
}
