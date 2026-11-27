import { useState } from "react";

import type { Brief } from "../api/types";
import { Icon } from "./Icon";

interface DailyBriefProps {
  brief: Brief | null;
  loading: boolean;
  refreshing: boolean;
  error: string | null;
  onRefresh: () => void;
  onSelect: (contentId: string, viewpointId: string) => void;
  sourceNames?: Record<string, string>;
}

const DEFAULT_HIGHLIGHT_COUNT = 2;

export function DailyBrief({
  brief,
  loading,
  refreshing,
  error,
  onRefresh,
  onSelect,
  sourceNames = {},
}: DailyBriefProps) {
  const [expanded, setExpanded] = useState(false);
  const visibleHighlights = expanded ? brief?.highlights ?? [] : brief?.highlights.slice(0, DEFAULT_HIGHLIGHT_COUNT) ?? [];
  const hiddenCount = Math.max((brief?.highlights.length ?? 0) - visibleHighlights.length, 0);

  return (
    <section className="daily-brief" aria-label="今日简报">
      <div className="brief-heading">
        <div className="brief-title"><span className="brief-icon"><Icon name="sparkles" size={21} /></span><div><p className="eyebrow">每日总览</p><h2>今日简报</h2></div></div>
        {brief && <time dateTime={brief.brief_date}>{brief.brief_date}</time>}
      </div>
      {loading && <p className="state-message" role="status">正在读取简报…</p>}
      {error && <div className="error-message" role="alert">{error}</div>}
      {brief?.status === "missing" && !loading && (
        <div className="brief-empty">
          <p>当天简报尚未生成，将按内容的原始发布日期归纳。</p>
          <button type="button" className="primary-button" onClick={onRefresh} disabled={refreshing}>
            {refreshing ? "正在生成简报…" : "生成今日简报"}
          </button>
        </div>
      )}
      {brief && brief.status !== "missing" && (
        <>
          {brief.is_stale && <p className="brief-stale">内容或观点已更新，简报需要刷新。</p>}
          <div className="brief-stats" aria-label="当日统计">
            <span>{brief.content_count} 条新内容</span>
            <span>{brief.interpretation_count} 条解读</span>
            <span>{brief.prediction_count} 项研判</span>
          </div>
          {brief.summary && <p className="brief-summary">{brief.summary}</p>}
          <div className="brief-highlights">
            {visibleHighlights.map((highlight) => (
              <button
                type="button"
                className="brief-highlight"
                key={`${highlight.content_id}-${highlight.viewpoint_id}`}
                onClick={() => onSelect(highlight.content_id, highlight.viewpoint_id)}
              >
                <span className="brief-source">{brief.source_names?.[highlight.content_id] ?? sourceNames[highlight.content_id] ?? "已入库来源"}</span>
                <span>{highlight.text}</span>
                <span className="citation-label">查看观点与证据</span>
              </button>
            ))}
            {brief.content_count > 0 && brief.highlights.length === 0 && (
              <p className="muted">当日暂无可归纳的结构化观点。</p>
            )}
          </div>
          {brief.highlights.length > DEFAULT_HIGHLIGHT_COUNT && (
            <button type="button" className="text-button brief-toggle" aria-expanded={expanded} onClick={() => setExpanded((value) => !value)}>
              {expanded ? "收起重点" : `展开其余 ${hiddenCount} 条重点`}
            </button>
          )}
          <p className="ai-label">AI 归纳 · 每项重点均可追溯</p>
          <button type="button" className="text-button" onClick={onRefresh} disabled={refreshing}>
            {refreshing ? "简报任务处理中…" : "刷新简报"}
          </button>
        </>
      )}
      {!brief && !loading && !error && <p className="muted">简报暂不可用。</p>}
    </section>
  );
}
