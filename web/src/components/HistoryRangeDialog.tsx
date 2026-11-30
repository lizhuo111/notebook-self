import { useState, type FormEvent } from "react";

import { apiClient } from "../api/client";
import type { RangeCandidateItem, RangePreviewResponse, Source } from "../api/types";
import { useDialogAccessibility } from "../hooks/useDialogAccessibility";

interface HistoryRangeDialogProps {
  source: Source;
  onClose: () => void;
  onQueued: () => void;
  onShowJobs: () => void;
}

function isoDaysAgo(days: number): string {
  const date = new Date(Date.now() - days * 86_400_000);
  return date.toLocaleDateString("en-CA");
}

function formatDuration(ms: number): string {
  if (!ms || ms <= 0) return "未知时长";
  const minutes = Math.max(1, Math.round(ms / 60_000));
  if (minutes < 60) return `${minutes} 分钟`;
  const hours = Math.floor(minutes / 60);
  const rem = minutes % 60;
  return rem > 0 ? `${hours} 小时 ${rem} 分钟` : `${hours} 小时`;
}

function formatDate(value: string | null): string {
  if (!value) return "日期未知";
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? "日期未知"
    : date.toLocaleDateString("zh-CN", { year: "numeric", month: "2-digit", day: "2-digit" });
}

export function HistoryRangeDialog({ source, onClose, onQueued, onShowJobs }: HistoryRangeDialogProps) {
  const [startDate, setStartDate] = useState(() => isoDaysAgo(30));
  const [endDate, setEndDate] = useState(() => isoDaysAgo(0));
  const [scanning, setScanning] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [preview, setPreview] = useState<RangePreviewResponse | null>(null);
  const [selectedUrls, setSelectedUrls] = useState<Set<string>>(new Set());
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);
  const { dialogRef, onKeyDown } = useDialogAccessibility(onClose);

  function applyPreset(days: number) {
    setStartDate(isoDaysAgo(days));
    setEndDate(isoDaysAgo(0));
    setError(null);
    setSuccess(null);
  }

  async function scan(event: FormEvent) {
    event.preventDefault();
    if (!startDate || !endDate) {
      setError("请选择完整的开始和结束日期");
      return;
    }
    if (startDate > endDate) {
      setError("开始日期不能晚于结束日期");
      return;
    }
    setScanning(true);
    setError(null);
    setSuccess(null);
    try {
      const result = await apiClient.previewSourceHistory(source.source_id, startDate, endDate);
      setPreview(result);
      const defaults = new Set(
        result.items
          .filter((item) => item.availability === "available" && !item.already_analyzed)
          .map((item) => item.canonical_url),
      );
      setSelectedUrls(defaults);
    } catch (reason) {
      setPreview(null);
      setError(reason instanceof Error ? reason.message : "历史内容扫描失败，请稍后重试");
    } finally {
      setScanning(false);
    }
  }

  function toggleUrl(item: RangeCandidateItem) {
    setSelectedUrls((current) => {
      const next = new Set(current);
      if (next.has(item.canonical_url)) next.delete(item.canonical_url);
      else next.add(item.canonical_url);
      return next;
    });
  }

  function selectAllUnanalyzed() {
    if (!preview) return;
    setSelectedUrls(new Set(
      preview.items
        .filter((item) => item.availability === "available" && !item.already_analyzed)
        .map((item) => item.canonical_url),
    ));
  }

  function clearSelection() {
    setSelectedUrls(new Set());
  }

  async function startAnalysis() {
    if (!preview || selectedUrls.size === 0) return;
    setSubmitting(true);
    setError(null);
    setSuccess(null);
    try {
      const response = await apiClient.analyzeSourceHistory(
        source.source_id,
        preview.start_date,
        preview.end_date,
        Array.from(selectedUrls),
      );
      setSuccess(`已创建历史分析批次，共排队 ${response.queued_count} 条内容。可在任务中心实时查看进度、随时停止或回撤。`);
      onQueued();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "无法创建历史分析批次，请稍后重试");
    } finally {
      setSubmitting(false);
    }
  }

  const selectedDuration = (preview?.items ?? [])
    .filter((item) => selectedUrls.has(item.canonical_url))
    .reduce((total, item) => total + (item.duration_ms ?? 0), 0);

  return (
    <div className="dialog-backdrop">
      <section
        className="dialog history-range-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="history-range-title"
        ref={dialogRef}
        tabIndex={-1}
        onKeyDown={onKeyDown}
      >
        <div className="dialog-heading">
          <div>
            <p className="eyebrow">定向历史回溯</p>
            <h2 id="history-range-title">按时间选段分析：{source.alias || source.name}</h2>
          </div>
          <button type="button" className="text-button" onClick={onClose} aria-label="关闭历史选段">关闭</button>
        </div>

        <div className="range-presets" role="group" aria-label="快捷时间段">
          <button type="button" className="secondary-button" onClick={() => applyPreset(30)}>近 30 天</button>
          <button type="button" className="secondary-button" onClick={() => applyPreset(90)}>近 90 天</button>
          <button type="button" className="secondary-button" onClick={() => applyPreset(180)}>近 180 天</button>
        </div>

        <form className="range-form" onSubmit={scan}>
          <div className="form-columns">
            <label>
              开始日期
              <input type="date" value={startDate} onChange={(event) => setStartDate(event.target.value)} required />
            </label>
            <label>
              结束日期
              <input type="date" value={endDate} onChange={(event) => setEndDate(event.target.value)} required />
            </label>
          </div>
          <p className="form-note">先仅扫描视频列表元数据，不消耗转写与大模型额度；确认勾选后再创建独立批次分析，不影响日常增量同步。</p>
          <button type="submit" className="primary-button" disabled={scanning || submitting}>
            {scanning ? "正在扫描该时段内容…" : "扫描该时段视频"}
          </button>
        </form>

        {error && <p className="error-message" role="alert">{error}</p>}
        {success && (
          <div className="success-message" role="status">
            <p>{success}</p>
            <button type="button" className="secondary-button" onClick={() => { onClose(); onShowJobs(); }}>前往任务中心</button>
          </div>
        )}

        {preview && (
          <section className="range-preview" aria-label="扫描结果清单">
            <div className="range-preview-header">
              <p className="muted">
                共发现 <strong>{preview.items.length}</strong> 条 · 已选 <strong>{selectedUrls.size}</strong> 条
                {selectedDuration > 0 ? `（预计时长 ${formatDuration(selectedDuration)}）` : ""}
              </p>
              <div className="inline-actions">
                <button type="button" className="text-button" onClick={selectAllUnanalyzed}>全选未分析</button>
                <button type="button" className="text-button" onClick={clearSelection}>清空选择</button>
              </div>
            </div>
            {preview.items.length === 0 ? (
              <p className="state-message">该时间段内没有发现可导入的历史内容。</p>
            ) : (
              <ul className="range-candidate-list">
                {preview.items.map((item) => {
                  const disabled = item.availability !== "available";
                  const checked = selectedUrls.has(item.canonical_url);
                  return (
                    <li key={item.canonical_url} className={`range-candidate ${item.already_analyzed ? "candidate-done" : ""}`}>
                      <label className="checkbox-label">
                        <input
                          type="checkbox"
                          checked={checked}
                          disabled={disabled || submitting}
                          onChange={() => toggleUrl(item)}
                        />
                        <span className="candidate-copy">
                          <strong>{item.title}</strong>
                          <span className="muted">
                            {formatDate(item.published_at)}
                            {item.duration_ms ? ` · ${formatDuration(item.duration_ms)}` : ""}
                            {item.already_analyzed ? " · 已分析" : item.already_in_library ? " · 已入库未分析" : ""}
                            {disabled ? " · 暂不可用" : ""}
                          </span>
                        </span>
                      </label>
                    </li>
                  );
                })}
              </ul>
            )}
            {preview.items.length > 0 && (
              <div className="inline-actions">
                <button
                  type="button"
                  className="primary-button"
                  disabled={submitting || selectedUrls.size === 0}
                  onClick={() => void startAnalysis()}
                >{submitting ? "正在创建分析批次…" : `开始分析所选（${selectedUrls.size} 条）`}</button>
              </div>
            )}
          </section>
        )}
      </section>
    </div>
  );
}
