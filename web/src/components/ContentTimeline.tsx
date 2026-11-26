import { useState, type FormEvent, type ReactNode } from "react";

import type { Content } from "../api/types";

interface ContentTimelineProps {
  items: Content[];
  loading: boolean;
  loadingMore: boolean;
  error: string | null;
  nextCursor: string | null;
  selectedId?: string;
  onSelect: (contentId: string) => void;
  onSearch?: (query: string) => void;
  onLoadMore: () => void;
  renderItemExtra?: (item: Content) => ReactNode;
}

function formatDate(value: string | null) {
  if (!value) return "发布日期未知";
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? "发布日期未知"
    : new Intl.DateTimeFormat("zh-CN", { month: "long", day: "numeric", hour: "2-digit", minute: "2-digit" }).format(date);
}

export function ContentTimeline({
  items,
  loading,
  loadingMore,
  error,
  nextCursor,
  selectedId,
  onSelect,
  onSearch,
  onLoadMore,
  renderItemExtra,
}: ContentTimelineProps) {
  const [search, setSearch] = useState("");
  function submit(event: FormEvent) {
    event.preventDefault();
    onSearch?.(search.trim());
  }
  return (
    <section className="content-timeline" aria-label="内容时间线">
      <div className="pane-heading"><h2>内容时间线</h2><span className="muted">最新优先</span></div>
      {onSearch && (
        <form className="search-form" role="search" onSubmit={submit}>
          <label className="sr-only" htmlFor="content-search">搜索本地内容</label>
          <input
            id="content-search"
            type="search"
            placeholder="搜索标题、观点、正文或转写"
            value={search}
            onChange={(event) => setSearch(event.target.value)}
          />
          <button type="submit" className="secondary-button">搜索</button>
          <p className="search-note">仅搜索已入库内容，不进行平台内容发现</p>
        </form>
      )}
      {loading && <p className="state-message" role="status">正在加载内容…</p>}
      {error && <div className="error-message" role="alert">{error}</div>}
      {!loading && !error && items.length === 0 && <p className="state-message">没有找到匹配的已入库内容</p>}
      <div className="timeline-entries">
        {items.map((item) => {
          const predictions = item.viewpoints.filter((viewpoint) => viewpoint.type === "prediction").length;
          const interpretations = item.viewpoints.length - predictions;
          return (
            <article className={`timeline-entry ${selectedId === item.id ? "selected" : ""}`} key={item.id}>
              <button type="button" className="entry-button" onClick={() => onSelect(item.id)}>
                <span className="entry-meta">
                  <span>{item.source_name}</span>
                  <time dateTime={item.published_at ?? undefined}>{formatDate(item.published_at)}</time>
                </span>
                <span className="entry-title">{item.title}</span>
                <span className="entry-summary">{item.summary ?? "尚未生成 AI 摘要，可在详情中查看处理状态。"}</span>
                <span className="entry-labels">
                  {item.unread && <span className="unread-label">未读</span>}
                  {interpretations > 0 && <span className="tag">{interpretations} 条解读</span>}
                  {predictions > 0 && <span className="tag prediction">{predictions} 项研判</span>}
                  {item.published_at_estimated && <span className="tag">日期为估算</span>}
                  {item.availability !== "available" && <span className="tag">内容暂不可用</span>}
                  {item.summary && <span className="ai-label">AI 归纳</span>}
                </span>
              </button>
              {renderItemExtra?.(item)}
            </article>
          );
        })}
      </div>
      {nextCursor && (
        <button type="button" className="secondary-button load-more" onClick={onLoadMore} disabled={loadingMore}>
          {loadingMore ? "正在加载…" : "加载更多"}
        </button>
      )}
    </section>
  );
}
