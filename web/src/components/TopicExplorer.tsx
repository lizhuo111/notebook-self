import { useEffect, useState, type FormEvent } from "react";

import { apiClient } from "../api/client";
import type { TopicSummary, ViewpointFeedItem, ViewpointType } from "../api/types";
import { platformName } from "../utils/contentLabels";
import { Icon } from "./Icon";

interface TopicExplorerProps {
  selectedViewpointId?: string;
  onSelect: (contentId: string, viewpointId: string) => void;
}

const typeFilters: Array<[ViewpointType | "", string]> = [
  ["", "全部观点"],
  ["prediction", "未来研判"],
  ["interpretation", "信息解读"],
];

function formatPublished(value: string | null) {
  if (!value) return "发布日期未知";
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? "发布日期未知"
    : new Intl.DateTimeFormat("zh-CN", { year: "numeric", month: "short", day: "numeric" }).format(date);
}

export function TopicExplorer({ selectedViewpointId, onSelect }: TopicExplorerProps) {
  const [topics, setTopics] = useState<TopicSummary[]>([]);
  const [selectedTopic, setSelectedTopic] = useState<string>("");
  const [typeFilter, setTypeFilter] = useState<ViewpointType | "">("");
  const [searchDraft, setSearchDraft] = useState("");
  const [query, setQuery] = useState("");
  const [viewpoints, setViewpoints] = useState<ViewpointFeedItem[]>([]);
  const [loadingTopics, setLoadingTopics] = useState(true);
  const [loadingViewpoints, setLoadingViewpoints] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    setLoadingTopics(true);
    apiClient.listTopics()
      .then((items) => { if (active) setTopics(items); })
      .catch((reason: unknown) => {
        if (active) setError(reason instanceof Error ? reason.message : "主题加载失败");
      })
      .finally(() => { if (active) setLoadingTopics(false); });
    return () => { active = false; };
  }, []);

  useEffect(() => {
    let active = true;
    setLoadingViewpoints(true);
    setError(null);
    apiClient.listViewpoints({
      topicKey: selectedTopic || undefined,
      type: typeFilter || undefined,
      q: query || undefined,
    })
      .then((items) => { if (active) setViewpoints(items); })
      .catch((reason: unknown) => {
        if (active) setError(reason instanceof Error ? reason.message : "观点列表加载失败");
      })
      .finally(() => { if (active) setLoadingViewpoints(false); });
    return () => { active = false; };
  }, [selectedTopic, typeFilter, query]);

  function submitSearch(event: FormEvent) {
    event.preventDefault();
    setQuery(searchDraft.trim());
  }

  return (
    <section className="topic-explorer" data-testid="topic-explorer" aria-label="观点主题">
      <div className="pane-heading timeline-heading">
        <div>
          <p className="eyebrow">跨博主同主题追踪</p>
          <h2>观点主题</h2>
        </div>
        <span className="timeline-count">
          {loadingViewpoints ? "正在读取" : `${viewpoints.length} 条观点`}
        </span>
      </div>
      <p className="form-note">按主题横向查看不同博主的独立解读与研判，保留各自出处与原文证据，不做强行合并。</p>

      <div className="topic-chips" role="group" aria-label="按主题筛选">
        <button
          type="button"
          className="filter-button"
          aria-pressed={selectedTopic === ""}
          onClick={() => setSelectedTopic("")}
        >全部主题</button>
        {topics.map((topic) => (
          <button
            key={topic.topic_key}
            type="button"
            className="filter-button"
            aria-pressed={selectedTopic === topic.topic_key}
            onClick={() => setSelectedTopic((current) => current === topic.topic_key ? "" : topic.topic_key)}
          >
            {topic.topic_label}
            <span className="topic-chip-meta">{topic.viewpoint_count} · {topic.source_count} 位博主</span>
          </button>
        ))}
        {!loadingTopics && topics.length === 0 && <span className="muted">尚无已提取主题</span>}
      </div>

      <form className="search-form" role="search" onSubmit={submitSearch}>
        <label className="sr-only" htmlFor="topic-viewpoint-search">搜索观点与主题</label>
        <div className="search-input-wrap">
          <Icon name="search" size={17} />
          <input
            id="topic-viewpoint-search"
            type="search"
            placeholder="搜索主题、观点陈述、论据或博主"
            value={searchDraft}
            onChange={(event) => setSearchDraft(event.target.value)}
          />
        </div>
        <button type="submit" className="secondary-button">搜索</button>
      </form>

      <div className="content-filter" role="group" aria-label="观点类型筛选">
        <span className="filter-label">类型</span>
        <div className="filter-options">
          {typeFilters.map(([value, label]) => (
            <button
              key={value || "all"}
              type="button"
              className="filter-button"
              aria-pressed={typeFilter === value}
              onClick={() => setTypeFilter(value)}
            >{label}</button>
          ))}
        </div>
      </div>

      {loadingViewpoints && <p className="state-message" role="status">正在加载观点…</p>}
      {error && <div className="error-message" role="alert">{error}</div>}
      {!loadingViewpoints && !error && viewpoints.length === 0 && (
        <div className="empty-state">
          <p>暂无符合条件的结构化观点</p>
          <p>导入并完成内容分析后，可按主题对比多位博主的研判与证据。</p>
        </div>
      )}

      <div className="timeline-entries">
        {viewpoints.map((item) => {
          const quote = item.evidence[0]?.quote;
          return (
            <article
              key={item.id}
              className={`timeline-entry platform-${item.platform} ${selectedViewpointId === item.id ? "selected" : ""}`}
            >
              <button type="button" className="entry-button" onClick={() => onSelect(item.content_id, item.id)}>
                <span className="entry-meta">
                  <span className="entry-source-wrap">
                    <span className="entry-avatar">{item.source_name.slice(0, 1)}</span>
                    <span className="entry-source">{item.source_name}</span>
                  </span>
                  <time dateTime={item.published_at ?? undefined}>{formatPublished(item.published_at)}</time>
                </span>
                <span className="entry-title">{item.statement}</span>
                {item.rationale && <span className="entry-summary">论据：{item.rationale}</span>}
                {quote && <span className="entry-summary">证据：“{quote}”</span>}
                <span className="entry-labels">
                  <span className={`tag ${item.type === "prediction" ? "prediction" : ""}`}>
                    {item.type === "prediction" ? "未来研判" : "信息解读"}
                  </span>
                  <span className="tag">{item.topic_label}</span>
                  <span className="tag platform-tag">{platformName(item.platform)}</span>
                  {item.direction && <span className="tag">方向：{item.direction}</span>}
                  {item.conditions.length > 0 && <span className="tag">含条件</span>}
                  <span className="ai-label">{item.edited_by_user ? "已由用户修订" : "AI 归纳，需核实"}</span>
                </span>
              </button>
            </article>
          );
        })}
      </div>
    </section>
  );
}
