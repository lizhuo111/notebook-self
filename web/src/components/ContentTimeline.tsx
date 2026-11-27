import { useState, type FormEvent, type ReactNode } from "react";

import type { Content } from "../api/types";
import { contentTypeName, platformName } from "../utils/contentLabels";
import { Icon } from "./Icon";

const contentTypeFilters = [
  ["", "全部"],
  ["article", "文章"],
  ["video", "视频"],
] as const;

interface ContentTimelineProps {
  items: Content[];
  loading: boolean;
  loadingMore: boolean;
  error: string | null;
  nextCursor: string | null;
  selectedId?: string;
  contentType?: string;
  onSelect: (contentId: string) => void;
  onSearch?: (query: string) => void;
  onContentType?: (contentType: string) => void;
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

function summaryPreview(value: string | null) {
  if (!value?.trim()) return "尚未生成 AI 摘要，可在详情中查看处理状态。";
  const summary = value.trim().replace(/\s+/g, " ");
  const characters = Array.from(summary);
  return characters.length > 160 ? `${characters.slice(0, 160).join("")}…` : summary;
}

export function ContentTimeline({
  items,
  loading,
  loadingMore,
  error,
  nextCursor,
  selectedId,
  contentType = "",
  onSelect,
  onSearch,
  onContentType,
  onLoadMore,
  renderItemExtra,
}: ContentTimelineProps) {
  const [search, setSearch] = useState("");
  function submit(event: FormEvent) {
    event.preventDefault();
    onSearch?.(search.trim());
  }
  function clearFilters() {
    setSearch("");
    onSearch?.("");
    onContentType?.("");
  }
  const hasFilters = Boolean(search.trim() || contentType);
  return (
    <section className="content-timeline" aria-label="内容时间线">
      <div className="pane-heading timeline-heading">
        <div><p className="eyebrow">持续收集，持续思考</p><h2>内容时间线</h2></div>
        <span className="timeline-count">{loading ? "正在读取" : `${items.length} 条内容`}</span>
      </div>
      {onSearch && (
        <form className="search-form" role="search" onSubmit={submit}>
          <label className="sr-only" htmlFor="content-search">搜索本地内容</label>
          <div className="search-input-wrap">
            <Icon name="search" size={17} />
            <input
              id="content-search"
              type="search"
              placeholder="搜索标题、观点、正文或转写"
              value={search}
              onChange={(event) => setSearch(event.target.value)}
            />
          </div>
          <button type="submit" className="secondary-button">搜索</button>
          <p className="search-note">仅搜索已入库内容，不进行平台内容发现</p>
        </form>
      )}
      {onContentType && (
        <div className="content-filter" role="group" aria-label="内容类型筛选">
          <span className="filter-label">浏览</span>
          <div className="filter-options">
            {contentTypeFilters.map(([value, label]) => (
              <button
                key={value || "all"}
                type="button"
                className="filter-button"
                aria-label={value ? label : "全部类型"}
                aria-pressed={contentType === value}
                onClick={() => onContentType(value)}
              >{label}</button>
            ))}
          </div>
        </div>
      )}
      {loading && (
        <div className="state-message loading-state" role="status">
          <span className="loading-spinner" aria-hidden="true" />
          <span>正在加载内容…<small>正在读取本地研究库，请稍候。</small></span>
        </div>
      )}
      {error && <div className="error-message" role="alert">{error}</div>}
      {!loading && !error && items.length === 0 && (
        <div className="empty-state">
          <p>{hasFilters ? "没有找到匹配的已入库内容" : "还没有已入库内容"}</p>
          <p>{hasFilters ? "试试其他关键词或内容类型。" : "使用右上角“导入内容”添加文章、知乎回答或视频。"}</p>
          {hasFilters && <button type="button" className="secondary-button" onClick={clearFilters}>清除筛选</button>}
        </div>
      )}
      <div className="timeline-entries">
        {items.map((item) => {
          const predictions = item.viewpoints.filter((viewpoint) => viewpoint.type === "prediction").length;
          const interpretations = item.viewpoints.length - predictions;
          return (
            <article className={`timeline-entry platform-${item.platform} ${selectedId === item.id ? "selected" : ""}`} key={item.id}>
              <button type="button" className="entry-button" onClick={() => onSelect(item.id)}>
                <span className="entry-meta">
                  <span className="entry-source-wrap"><span className="entry-avatar">{item.source_name.slice(0, 1)}</span><span className="entry-source">{item.source_name}</span></span>
                  <time dateTime={item.published_at ?? undefined}>{formatDate(item.published_at)}</time>
                </span>
                <span className="entry-title">{item.unread && <span className="unread-dot" aria-hidden="true" />}{item.title}</span>
                <span className="entry-summary">{summaryPreview(item.summary)}</span>
                <span className="entry-labels">
                  <span className="tag platform-tag">{platformName(item.platform)}</span>
                  <span className="tag content-type-tag">{contentTypeName(item.content_type)}</span>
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
