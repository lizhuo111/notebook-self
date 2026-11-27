import { useCallback, useEffect, useRef, useState } from "react";

import { apiClient } from "../api/client";
import { appEvents } from "../api/events";
import type { Job } from "../api/types";

const JOB_POLL_INTERVAL = 5_000;

const statusLabels: Record<Job["status"], string> = {
  queued: "等待处理",
  running: "正在处理",
  failed: "处理失败",
  succeeded: "已完成",
};

const kindLabels: Record<string, string> = {
  discover: "来源内容发现",
  download: "视频下载",
  transcribe: "语音转写",
  analyze: "观点分析",
  brief: "每日简报",
};

function kindLabel(kind: string) {
  return kindLabels[kind] ?? `其他任务（${kind}）`;
}

interface JobCenterProps {
  onSelectContent?: (contentId: string) => void;
}

export function JobCenter({ onSelectContent }: JobCenterProps = {}) {
  const [jobs, setJobs] = useState<Job[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<{ type: "success" | "error"; text: string } | null>(null);
  const [retrying, setRetrying] = useState<string | null>(null);
  const [lastUpdatedAt, setLastUpdatedAt] = useState<Date | null>(null);
  const [revision, setRevision] = useState(0);
  const previousActiveRef = useRef<number | null>(null);
  const reload = useCallback(() => setRevision((value) => value + 1), []);
  const hasActiveJobs = jobs.some((job) => job.status === "queued" || job.status === "running");
  const activeCount = jobs.filter((job) => job.status === "queued" || job.status === "running").length;

  useEffect(() => {
    let active = true;
    setLoading(true);
    apiClient.listJobs()
      .then((items) => {
        if (active) {
          const nextActive = items.filter((job) => job.status === "queued" || job.status === "running").length;
          if (previousActiveRef.current !== null && nextActive < previousActiveRef.current) {
            appEvents.emit("jobs-settled", { completedCount: previousActiveRef.current - nextActive });
          }
          previousActiveRef.current = nextActive;
          setJobs(items);
          setError(null);
          setLastUpdatedAt(new Date());
        }
      })
      .catch((reason: unknown) => {
        if (active) setError(reason instanceof Error ? reason.message : "任务加载失败");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [revision]);

  useEffect(() => {
    if (!hasActiveJobs) return;
    const interval = window.setInterval(reload, JOB_POLL_INTERVAL);
    const refreshWhenVisible = () => {
      if (document.visibilityState === "visible") reload();
    };
    document.addEventListener("visibilitychange", refreshWhenVisible);
    return () => {
      window.clearInterval(interval);
      document.removeEventListener("visibilitychange", refreshWhenVisible);
    };
  }, [hasActiveJobs, reload]);

  async function retry(job: Job) {
    setRetrying(job.id);
    setError(null);
    setFeedback(null);
    try {
      const result = await apiClient.retryJob(job.id);
      setJobs((current) => current.map((item) => item.id === result.id ? result : item));
      setFeedback({ type: "success", text: `${kindLabel(result.kind)}已重新排队，请等待后台处理。` });
      reload();
    } catch (reason) {
      setFeedback({
        type: "error",
        text: `重试失败：${reason instanceof Error ? reason.message : "请稍后再试"}`,
      });
    } finally {
      setRetrying(null);
    }
  }

  return (
    <section className="job-center" aria-label="处理任务" aria-busy={loading}>
      <div className="pane-heading">
        <div>
          <p className="eyebrow">后台处理</p>
          <h2>任务中心</h2>
          <p className="muted job-refresh-state">
            {hasActiveJobs ? `${activeCount} 项任务等待或处理中，每 5 秒自动刷新` : "没有等待或处理中的任务"}
          </p>
        </div>
        <button
          type="button"
          className="secondary-button"
          onClick={() => {
            setFeedback(null);
            reload();
          }}
          disabled={loading || retrying !== null}
        >重新加载任务</button>
      </div>
      {lastUpdatedAt && <p className="form-note job-updated-at">上次更新：{lastUpdatedAt.toLocaleTimeString("zh-CN")}</p>}
      {loading && jobs.length === 0 && <p role="status" className="state-message">正在读取任务…</p>}
      {error && (
        <div role="alert" className="error-message">
          <p>{error}</p>
          {jobs.length > 0 && <p>自动刷新暂时失败，当前显示上次成功读取的任务状态。</p>}
        </div>
      )}
      {feedback && (feedback.type === "error"
        ? <p role="alert" className="error-message">{feedback.text}</p>
        : <p role="status" className="success-message">{feedback.text}</p>)}
      {!loading && !error && jobs.length === 0 && <p className="state-message">暂无处理任务。</p>}
      <div className="job-list">
        {jobs.map((job) => {
          const inRetryBackoff = job.status === "queued" && job.attempt > 0 && Boolean(job.last_error || job.last_failed_at);
          return (
            <article className="job-item" key={job.id}>
              <div className="job-heading">
                <h3>{kindLabel(job.kind)}</h3>
                <span className={`tag job-${job.status}`}>{inRetryBackoff ? "等待自动重试" : statusLabels[job.status]}</span>
              </div>
              {(job.content_title || job.source_name) && (
                <p className="job-target">
                  {job.source_name && <span>{job.source_name}</span>}
                  {job.source_name && job.content_title && " · "}
                  {job.content_title && <strong>{job.content_title}</strong>}
                </p>
              )}
              <p className="muted">
                尝试次数：{job.attempt} · <time dateTime={job.updated_at}>{new Date(job.updated_at).toLocaleString("zh-CN")}</time>
              </p>
              {inRetryBackoff && (
                <p className="form-note">
                  下次自动重试：<time dateTime={job.run_after}>{new Date(job.run_after).toLocaleString("zh-CN")}</time>
                </p>
              )}
              {(job.status === "failed" || inRetryBackoff) && job.last_error && (
                <p className="error-message">
                  <strong>{inRetryBackoff ? "上次失败原因：" : "失败原因："}</strong>
                  <span>{job.last_error}</span>
                </p>
              )}
              <div className="inline-actions">
                {job.content_id && onSelectContent && (
                  <button
                    type="button"
                    className="text-button"
                    onClick={() => onSelectContent(job.content_id!)}
                  >查看关联内容</button>
                )}
                {job.status === "failed" && (
                  <button
                    type="button"
                    className="secondary-button"
                    onClick={() => void retry(job)}
                    disabled={retrying !== null}
                  >{retrying === job.id ? "正在重新排队…" : "重试任务"}</button>
                )}
              </div>
            </article>
          );
        })}
      </div>
      <p className="form-note">状态以后端返回为准，不显示估算进度。刷新页面不会取消任务；任务需要后台工作进程运行。</p>
    </section>
  );
}
