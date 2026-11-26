import type { Brief } from "../api/types";

interface DailyBriefProps {
  brief: Brief | null;
  loading: boolean;
  refreshing: boolean;
  error: string | null;
  onRefresh: () => void;
  onSelect: (contentId: string, viewpointId: string) => void;
  sourceNames?: Record<string, string>;
}

export function DailyBrief({
  brief,
  loading,
  refreshing,
  error,
  onRefresh,
  onSelect,
  sourceNames = {},
}: DailyBriefProps) {
  return (
    <section className="daily-brief" aria-label="今日简报">
      <div className="brief-heading">
        <div><p className="eyebrow">每日总览</p><h2>今日简报</h2></div>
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
            {brief.highlights.map((highlight) => (
              <button
                type="button"
                className="brief-highlight"
                key={`${highlight.content_id}-${highlight.viewpoint_id}`}
                onClick={() => onSelect(highlight.content_id, highlight.viewpoint_id)}
              >
                <span className="brief-source">{sourceNames[highlight.content_id] ?? "已入库来源"}</span>
                <span>{highlight.text}</span>
                <span className="citation-label">查看观点与证据</span>
              </button>
            ))}
            {brief.content_count > 0 && brief.highlights.length === 0 && (
              <p className="muted">当日暂无可归纳的结构化观点。</p>
            )}
          </div>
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
