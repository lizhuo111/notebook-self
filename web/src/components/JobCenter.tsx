import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { ApiError, apiClient } from "../api/client";
import { appEvents } from "../api/events";
import type { IngestionBatch, Job, QueueTask } from "../api/types";

const JOB_POLL_INTERVAL = 2_000;

const runningStageLabels: Record<string, string> = {
  discover: "正在获取视频列表",
  download: "正在下载",
  transcribe: "正在转录",
  analyze: "正在总结",
  classify_topics: "正在归类议题",
  backfill_topic: "正在回扫历史观点",
  brief: "正在生成简报",
};

const queuedStageLabels: Record<string, string> = {
  discover: "等待获取列表",
  download: "等待下载",
  transcribe: "等待转录",
  analyze: "等待总结",
  classify_topics: "等待归类议题",
  backfill_topic: "等待回扫历史",
  brief: "等待生成简报",
};

const failedStageLabels: Record<string, string> = {
  discover: "获取列表失败",
  download: "下载失败",
  transcribe: "转录失败",
  analyze: "总结失败",
  classify_topics: "议题归类失败",
  backfill_topic: "历史回扫失败",
  brief: "生成简报失败",
};

const fallbackTitles: Record<string, string> = {
  discover: "同步博主最新内容",
  download: "下载视频音频",
  transcribe: "语音转录",
  analyze: "观点总结",
  classify_topics: "议题自动归类",
  backfill_topic: "议题历史回扫",
  brief: "每日简报",
};

const batchKindLabels: Record<string, string> = {
  initial: "首次导入",
  resubscribe: "重新回溯",
  range: "历史时间选段",
};

function tasksFromJobsFallback(jobs: Job[]): QueueTask[] {
  const result: QueueTask[] = [];
  let rank = 1;
  const activeJobs = [
    ...jobs.filter((item) => item.status === "running"),
    ...jobs.filter((item) => item.status === "queued"),
  ];
  const failedJobs = jobs.filter((item) => item.status === "failed");

  for (const item of [...activeJobs, ...failedJobs]) {
    const retryBackoff = item.status === "queued" && item.attempt > 0 && Boolean(item.last_error || item.last_failed_at);
    const stageLabel = item.status === "running"
      ? (runningStageLabels[item.kind] ?? "正在处理")
      : item.status === "queued"
        ? (retryBackoff ? "等待自动重试" : (queuedStageLabels[item.kind] ?? "等待处理"))
        : (failedStageLabels[item.kind] ?? "处理失败");
    result.push({
      job_id: item.id,
      kind: item.kind,
      status: item.status as QueueTask["status"],
      title: item.content_title || item.source_name || fallbackTitles[item.kind] || item.kind,
      source_name: item.content_title ? item.source_name : null,
      content_id: item.content_id,
      batch_id: item.batch_id,
      stage_label: stageLabel,
      progress_percent: null,
      progress_detail: null,
      queue_position: item.status === "queued" ? (item.queue_position ?? rank++) : null,
      retry_backoff: retryBackoff,
      run_after: item.run_after,
      last_error: item.status === "failed" || retryBackoff ? item.last_error : null,
      updated_at: item.updated_at,
    });
  }
  return result;
}

interface JobCenterProps {
  onSelectContent?: (contentId: string) => void;
}

export function JobCenter({ onSelectContent }: JobCenterProps = {}) {
  const [tasks, setTasks] = useState<QueueTask[]>([]);
  const [batches, setBatches] = useState<IngestionBatch[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<{ type: "success" | "error"; text: string } | null>(null);
  const [busyJobId, setBusyJobId] = useState<string | null>(null);
  const [stoppingBatch, setStoppingBatch] = useState<string | null>(null);
  const [confirmRollback, setConfirmRollback] = useState<{ batchId: string; force: boolean; reason?: string } | null>(null);
  const [revision, setRevision] = useState(0);
  const previousActiveRef = useRef<number | null>(null);
  const reload = useCallback(() => setRevision((value) => value + 1), []);

  const runningTasks = useMemo(() => tasks.filter((item) => item.status === "running"), [tasks]);
  const queuedTasks = useMemo(() => tasks.filter((item) => item.status === "queued"), [tasks]);
  const failedTasks = useMemo(() => tasks.filter((item) => item.status === "failed"), [tasks]);
  const activeCount = runningTasks.length + queuedTasks.length;
  const hasActiveJobs = activeCount > 0;

  const runningBatches = useMemo(() => batches.filter((item) => item.status === "running"), [batches]);
  const pastBatches = useMemo(
    () => batches.filter((item) => item.status !== "running" && item.status !== "rolled_back"),
    [batches],
  );

  useEffect(() => {
    let active = true;
    setLoading(true);
    const listBatchesSafe = typeof apiClient.listBatches === "function"
      ? apiClient.listBatches().catch(() => [] as IngestionBatch[])
      : Promise.resolve([] as IngestionBatch[]);

    async function load() {
      let nextTasks: QueueTask[] | null = null;
      if (typeof apiClient.getQueueSummary === "function") {
        try {
          const summary = await apiClient.getQueueSummary();
          if (summary && Array.isArray(summary.tasks)) {
            nextTasks = summary.tasks;
          }
        } catch {
          // Fall back to listJobs if summary fails transiently.
        }
      }
      if (nextTasks === null) {
        const items = await apiClient.listJobs();
        nextTasks = tasksFromJobsFallback(items);
      }
      const batchItems = await listBatchesSafe;
      return { nextTasks, batchItems };
    }

    load()
      .then(({ nextTasks, batchItems }) => {
        if (!active) return;
        const nextActive = nextTasks.filter((item) => item.status === "running" || item.status === "queued").length;
        if (previousActiveRef.current !== null && nextActive < previousActiveRef.current) {
          appEvents.emit("jobs-settled", { completedCount: previousActiveRef.current - nextActive });
        }
        previousActiveRef.current = nextActive;
        setTasks(nextTasks);
        setBatches(batchItems);
        setError(null);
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

  async function retry(task: QueueTask) {
    setBusyJobId(task.job_id);
    setError(null);
    setFeedback(null);
    try {
      await apiClient.retryJob(task.job_id);
      setFeedback({ type: "success", text: `「${task.title}」已重新加入队列。` });
      reload();
    } catch (reason) {
      setFeedback({
        type: "error",
        text: `重试失败：${reason instanceof Error ? reason.message : "请稍后再试"}`,
      });
    } finally {
      setBusyJobId(null);
    }
  }

  async function dismiss(task: QueueTask) {
    setBusyJobId(task.job_id);
    setError(null);
    setFeedback(null);
    try {
      await apiClient.dismissJob(task.job_id);
      setTasks((current) => current.filter((item) => item.job_id !== task.job_id));
      reload();
    } catch (reason) {
      setFeedback({
        type: "error",
        text: `移除失败：${reason instanceof Error ? reason.message : "请稍后再试"}`,
      });
    } finally {
      setBusyJobId(null);
    }
  }

  async function handleStopBatch(batch: IngestionBatch, rollback: boolean, force = false) {
    setStoppingBatch(batch.id);
    setFeedback(null);
    try {
      const updated = await apiClient.stopBatch(batch.id, { rollback, force });
      setBatches((current) => current.map((item) => item.id === updated.id ? updated : item));
      setConfirmRollback(null);
      setFeedback({
        type: "success",
        text: rollback ? "已停止并回撤本批次的全部内容、摘要与观点。" : "已停止本批次剩余任务，已完成内容已保留。",
      });
      reload();
    } catch (reason) {
      if (rollback && !force && reason instanceof ApiError && reason.status === 409) {
        setConfirmRollback({ batchId: batch.id, force: true, reason: reason.message });
      } else {
        setFeedback({
          type: "error",
          text: `操作失败：${reason instanceof Error ? reason.message : "请稍后再试"}`,
        });
      }
    } finally {
      setStoppingBatch(null);
    }
  }

  const summaryParts = [
    runningTasks.length > 0 ? `${runningTasks.length} 项进行中` : null,
    queuedTasks.length > 0 ? `${queuedTasks.length} 项待启动` : null,
    failedTasks.length > 0 ? `${failedTasks.length} 项失败` : null,
  ].filter(Boolean);

  function renderBatchCard(batch: IngestionBatch) {
    return (
      <article className="batch-live-strip" key={batch.id}>
        <div className="batch-live-header">
          <strong>{batch.source_name || "来源导入"} · {batchKindLabels[batch.kind] ?? batch.kind}</strong>
          <span className="muted">
            已入库 {batch.item_count} 条{batch.active_jobs > 0 ? ` · 剩余 ${batch.active_jobs} 项` : ""}
          </span>
        </div>
        <div className="inline-actions">
          {batch.status === "running" && (
            <button
              type="button"
              className="secondary-button batch-mini-btn"
              disabled={stoppingBatch !== null}
              onClick={() => void handleStopBatch(batch, false)}
            >{stoppingBatch === batch.id ? "处理中…" : "仅停止"}</button>
          )}
          <button
            type="button"
            className="text-button danger-text-button batch-mini-btn"
            disabled={stoppingBatch !== null}
            onClick={() => setConfirmRollback({ batchId: batch.id, force: false })}
          >停止并回撤</button>
        </div>
        {confirmRollback?.batchId === batch.id && (
          <div className="confirmation" role="alertdialog" aria-label="确认回撤批次">
            <p>{confirmRollback.reason || "回撤将停止剩余任务，并删除本批次新增的内容条目、AI 摘要与观点。"}</p>
            <div className="inline-actions">
              <button
                type="button"
                className="primary-button"
                disabled={stoppingBatch !== null}
                onClick={() => void handleStopBatch(batch, true, confirmRollback.force)}
              >{confirmRollback.force ? "确认包含人工修订并全部回撤" : "确认回撤本批次"}</button>
              <button
                type="button"
                className="secondary-button"
                disabled={stoppingBatch !== null}
                onClick={() => setConfirmRollback(null)}
              >取消</button>
            </div>
          </div>
        )}
      </article>
    );
  }

  return (
    <section className="job-center" aria-label="处理任务" aria-busy={loading}>
      <div className="pane-heading">
        <div>
          <p className="eyebrow">后台队列</p>
          <h2>任务中心</h2>
          <p className="muted job-refresh-state">
            {summaryParts.length > 0 ? summaryParts.join(" · ") : "当前没有进行中或失败的任务"}
          </p>
        </div>
        <button
          type="button"
          className="secondary-button"
          onClick={() => {
            setFeedback(null);
            reload();
          }}
          disabled={loading || busyJobId !== null}
        >刷新</button>
      </div>

      {loading && tasks.length === 0 && <p role="status" className="state-message">正在读取任务…</p>}
      {error && (
        <div role="alert" className="error-message">
          <p>{error}</p>
        </div>
      )}
      {feedback && (feedback.type === "error"
        ? <p role="alert" className="error-message">{feedback.text}</p>
        : <p role="status" className="success-message">{feedback.text}</p>)}

      {runningBatches.length > 0 && (
        <div className="batch-live-group" aria-label="正在导入的批次">
          {runningBatches.map(renderBatchCard)}
        </div>
      )}

      {!loading && !error && tasks.length === 0 && (
        <div className="dl-empty">
          <p className="state-message">所有任务均已处理完成，已完成内容可直接回主界面阅读。</p>
        </div>
      )}

      {runningTasks.length > 0 && (
        <section className="dl-section" aria-label="正在任务中">
          <h3 className="dl-section-title">正在进行（{runningTasks.length}）</h3>
          <div className="dl-list">
            {runningTasks.map((task) => {
              const hasPercent = typeof task.progress_percent === "number";
              return (
                <article className="dl-item dl-item-running" key={task.job_id}>
                  <div className="dl-title-row">
                    {task.content_id && onSelectContent ? (
                      <button
                        type="button"
                        className="dl-title-link"
                        onClick={() => onSelectContent(task.content_id!)}
                      >{task.title}</button>
                    ) : (
                      <strong className="dl-title">{task.title}</strong>
                    )}
                    {task.source_name && <span className="dl-source">{task.source_name}</span>}
                  </div>
                  <div className="dl-status-row">
                    <span className="dl-stage-text">
                      {task.stage_label}
                      {hasPercent ? ` ${task.progress_percent}%` : "…"}
                      {task.progress_detail ? ` · ${task.progress_detail}` : ""}
                    </span>
                  </div>
                  <div
                    className="dl-progress-track"
                    role="progressbar"
                    aria-label={`${task.title}进度`}
                    aria-valuemin={0}
                    aria-valuemax={100}
                    aria-valuenow={hasPercent ? task.progress_percent! : undefined}
                  >
                    {hasPercent ? (
                      <div className="dl-progress-fill" style={{ width: `${task.progress_percent}%` }} />
                    ) : (
                      <div className="dl-progress-indeterminate" />
                    )}
                  </div>
                </article>
              );
            })}
          </div>
        </section>
      )}

      {queuedTasks.length > 0 && (
        <section className="dl-section" aria-label="待启动任务">
          <h3 className="dl-section-title">待启动（{queuedTasks.length}）</h3>
          <div className="dl-list">
            {queuedTasks.map((task) => (
              <article className="dl-item dl-item-queued" key={task.job_id}>
                <div className="dl-title-row">
                  {task.content_id && onSelectContent ? (
                    <button
                      type="button"
                      className="dl-title-link"
                      onClick={() => onSelectContent(task.content_id!)}
                    >{task.title}</button>
                  ) : (
                    <strong className="dl-title">{task.title}</strong>
                  )}
                  {task.source_name && <span className="dl-source">{task.source_name}</span>}
                </div>
                <div className="dl-status-row">
                  <span className="dl-stage-muted">
                    {task.stage_label}
                    {task.queue_position ? ` · 排队第 ${task.queue_position} 位` : ""}
                  </span>
                </div>
                {task.retry_backoff && task.last_error && (
                  <p className="dl-error-note">{task.last_error}</p>
                )}
              </article>
            ))}
          </div>
        </section>
      )}

      {failedTasks.length > 0 && (
        <section className="dl-section" aria-label="任务失败">
          <h3 className="dl-section-title">处理失败（{failedTasks.length}）</h3>
          <div className="dl-list">
            {failedTasks.map((task) => (
              <article className="dl-item dl-item-failed" key={task.job_id}>
                <div className="dl-title-row">
                  {task.content_id && onSelectContent ? (
                    <button
                      type="button"
                      className="dl-title-link"
                      onClick={() => onSelectContent(task.content_id!)}
                    >{task.title}</button>
                  ) : (
                    <strong className="dl-title">{task.title}</strong>
                  )}
                  {task.source_name && <span className="dl-source">{task.source_name}</span>}
                </div>
                <div className="dl-status-row">
                  <span className="dl-stage-failed">{task.stage_label}</span>
                  <div className="dl-item-actions">
                    <button
                      type="button"
                      className="secondary-button dl-action-btn"
                      onClick={() => void retry(task)}
                      disabled={busyJobId !== null}
                    >{busyJobId === task.job_id ? "处理中…" : "重试"}</button>
                    <button
                      type="button"
                      className="text-button dl-action-btn"
                      onClick={() => void dismiss(task)}
                      disabled={busyJobId !== null}
                    >移除</button>
                  </div>
                </div>
                {task.last_error && <p className="dl-error-note">{task.last_error}</p>}
              </article>
            ))}
          </div>
        </section>
      )}

      {pastBatches.length > 0 && (
        <details className="batch-history-details">
          <summary>近期导入批次（{pastBatches.length} 个，可回撤）</summary>
          <div className="batch-live-group">
            {pastBatches.map(renderBatchCard)}
          </div>
        </details>
      )}
    </section>
  );
}
