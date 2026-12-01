import { useCallback, useEffect, useMemo, useState } from "react";

import { apiClient } from "../api/client";
import type { TopicSynthesis, TopicTimelineNode, TopicTimelineResponse } from "../api/types";

interface TopicTimelineViewProps {
  topicId: string;
  selectedContentId?: string;
  refreshKey?: number;
  onSelectContent: (contentId: string, viewpointId?: string) => void;
  onOpenPool: () => void;
  onBackfillStarted?: () => void;
}

const BLOGGER_PALETTE = ["#b54c22", "#1e6b8a", "#218366", "#7c4d9e", "#9a6700", "#a63a50"];

function colorForSource(sourceId: string): string {
  let hash = 0;
  for (let i = 0; i < sourceId.length; i += 1) {
    hash = (hash * 31 + sourceId.charCodeAt(i)) | 0;
  }
  return BLOGGER_PALETTE[Math.abs(hash) % BLOGGER_PALETTE.length];
}

function monthKey(iso: string | null): string {
  if (!iso) return "日期未知";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "日期未知";
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  return `${y}-${m}`;
}

function dayKey(iso: string | null): string {
  if (!iso) return "未知";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "未知";
  return `${String(d.getMonth() + 1).padStart(2, "0")}/${String(d.getDate()).padStart(2, "0")}`;
}

export function TopicTimelineView({
  topicId,
  selectedContentId,
  refreshKey = 0,
  onSelectContent,
  onOpenPool,
  onBackfillStarted,
}: TopicTimelineViewProps) {
  const [data, setData] = useState<TopicTimelineResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [viewMode, setViewMode] = useState<"timeline" | "blogger">("timeline");
  const [monthFilter, setMonthFilter] = useState("");
  const [sourceFilter, setSourceFilter] = useState("");
  const [onlyPredictions, setOnlyPredictions] = useState(false);

  const [synthesis, setSynthesis] = useState<TopicSynthesis | null>(null);
  const [synthesisOpen, setSynthesisOpen] = useState(false);
  const [synthesizing, setSynthesizing] = useState(false);
  const [synthesisError, setSynthesisError] = useState<string | null>(null);
  const [rescanning, setRescanning] = useState(false);

  useEffect(() => {
    setMonthFilter("");
    setSourceFilter("");
    setOnlyPredictions(false);
    setSynthesis(null);
    setSynthesisOpen(false);
    setSynthesisError(null);
  }, [topicId]);

  const load = useCallback(() => {
    let active = true;
    setLoading(true);
    setError(null);
    apiClient.getResearchTopicTimeline(topicId, {
      ...(monthFilter ? { month: monthFilter } : {}),
      ...(sourceFilter ? { sourceId: sourceFilter } : {}),
      ...(onlyPredictions ? { onlyPredictions: true } : {}),
    })
      .then((res) => {
        if (!active) return;
        setData(res);
        if (res.synthesis) setSynthesis(res.synthesis);
      })
      .catch((reason: unknown) => {
        if (active) setError(reason instanceof Error ? reason.message : "议题时间轴加载失败");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => { active = false; };
  }, [topicId, monthFilter, sourceFilter, onlyPredictions, refreshKey]);

  useEffect(() => load(), [load]);

  async function loadMore() {
    if (!data?.next_cursor || loadingMore) return;
    setLoadingMore(true);
    setError(null);
    try {
      const next = await apiClient.getResearchTopicTimeline(topicId, {
        ...(monthFilter ? { month: monthFilter } : {}),
        ...(sourceFilter ? { sourceId: sourceFilter } : {}),
        ...(onlyPredictions ? { onlyPredictions: true } : {}),
        cursor: data.next_cursor,
      });
      setData((current) => {
        if (!current) return next;
        const known = new Set(current.items.map((item) => item.content_id));
        return {
          ...next,
          items: [...current.items, ...next.items.filter((item) => !known.has(item.content_id))],
        };
      });
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "更多时间轴节点加载失败");
    } finally {
      setLoadingMore(false);
    }
  }

  async function handleSynthesize(force = false) {
    if (synthesisOpen && synthesis && !force && !synthesis.is_stale) {
      setSynthesisOpen(false);
      return;
    }
    setSynthesisOpen(true);
    if (synthesis && !force && !synthesis.is_stale) return;
    setSynthesizing(true);
    setSynthesisError(null);
    try {
      const result = await apiClient.synthesizeResearchTopic(topicId, force);
      setSynthesis(result);
    } catch (reason) {
      setSynthesisError(reason instanceof Error ? reason.message : "AI 梳理失败，请稍后重试");
    } finally {
      setSynthesizing(false);
    }
  }

  async function handleBackfill() {
    setRescanning(true);
    try {
      await apiClient.backfillResearchTopic(topicId);
      onBackfillStarted?.();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "无法触发历史回扫");
    } finally {
      setRescanning(false);
    }
  }

  const groupedByMonth = useMemo(() => {
    const months = new Map<string, Map<string, TopicTimelineNode[]>>();
    for (const node of data?.items ?? []) {
      const m = monthKey(node.published_at);
      const d = dayKey(node.published_at);
      if (!months.has(m)) months.set(m, new Map());
      const byDay = months.get(m)!;
      if (!byDay.has(d)) byDay.set(d, []);
      byDay.get(d)!.push(node);
    }
    return Array.from(months.entries());
  }, [data?.items]);

  const groupedByBlogger = useMemo(() => {
    const map = new Map<string, { sourceId: string; sourceName: string; items: TopicTimelineNode[] }>();
    for (const node of data?.items ?? []) {
      const existing = map.get(node.source_id);
      if (existing) existing.items.push(node);
      else map.set(node.source_id, { sourceId: node.source_id, sourceName: node.source_name, items: [node] });
    }
    return Array.from(map.values());
  }, [data?.items]);

  const viewpointToContent = useMemo(() => {
    const m = new Map<string, string>();
    for (const node of data?.items ?? []) {
      for (const vid of node.topic_viewpoint_ids) {
        m.set(vid, node.content_id);
      }
    }
    return m;
  }, [data?.items]);

  function renderCompactNode(node: TopicTimelineNode, showDateInline = false) {
    const dotColor = colorForSource(node.source_id);
    const isSelected = selectedContentId === node.content_id;
    return (
      <article className={`tl-node ${isSelected ? "selected" : ""}`} key={node.content_id}>
        <button
          type="button"
          className="tl-node-button"
          onClick={() => onSelectContent(node.content_id, node.primary_viewpoint_id)}
        >
          <span className="tl-node-main">
            <span className="tl-headline-row">
              {node.has_prediction && <span className="tag prediction">研判</span>}
              <span className="tl-headline">{node.headline}</span>
            </span>
            <span className="tl-sub">
              <span className="tl-blogger-badge">
                <span className="blogger-mini-dot" style={{ background: dotColor }} aria-hidden="true" />
                {node.source_name}
              </span>
              {showDateInline && <span>· {dayKey(node.published_at)}</span>}
              <span className="tl-video-ref">· 《{node.title}》</span>
            </span>
          </span>
          <span className="tl-node-right">
            <span className="tag">{node.viewpoint_count} 论点</span>
          </span>
        </button>
      </article>
    );
  }

  return (
    <section className="topic-timeline-view" data-testid="topic-timeline" aria-label="议题时间轴">
      <div className="pane-heading timeline-heading">
        <div>
          <p className="eyebrow">
            研究议题{data ? ` · ${data.topic.video_count} 期视频 · ${data.topic.viewpoint_count} 条论点` : ""}
          </p>
          <h2>{data?.topic.name ?? "正在加载议题…"}</h2>
          {data?.topic.description && <p className="muted">{data.topic.description}</p>}
        </div>
        <div className="inline-actions">
          <button
            type="button"
            className={synthesisOpen ? "primary-button" : "secondary-button"}
            disabled={synthesizing || !data || data.items.length === 0}
            onClick={() => void handleSynthesize(false)}
          >
            {synthesizing ? "正在梳理…" : synthesisOpen ? "收起 AI 梳理" : "✦ AI 梳理演变"}
          </button>
          <button type="button" className="text-button" disabled={rescanning} onClick={() => void handleBackfill()}>
            {rescanning ? "排队中…" : "回扫历史"}
          </button>
          <button type="button" className="text-button" onClick={onOpenPool}>补充观点</button>
        </div>
      </div>

      <div className="topic-toolbar" role="toolbar" aria-label="议题筛选与视图切换">
        <div className="filter-options" role="group" aria-label="视图切换">
          <button type="button" className="filter-button" aria-pressed={viewMode === "timeline"} onClick={() => setViewMode("timeline")}>时间轴</button>
          <button type="button" className="filter-button" aria-pressed={viewMode === "blogger"} onClick={() => setViewMode("blogger")}>按博主</button>
        </div>
        {data && data.available_months.length > 1 && (
          <div className="filter-options" role="group" aria-label="按月份筛选">
            <button type="button" className="filter-button" aria-pressed={monthFilter === ""} onClick={() => setMonthFilter("")}>全部月份</button>
            {data.available_months.map((m) => (
              <button key={m} type="button" className="filter-button" aria-pressed={monthFilter === m} onClick={() => setMonthFilter(monthFilter === m ? "" : m)}>{m}</button>
            ))}
          </div>
        )}
        {data && data.available_sources.length > 1 && (
          <div className="filter-options" role="group" aria-label="按博主筛选">
            <button type="button" className="filter-button" aria-pressed={sourceFilter === ""} onClick={() => setSourceFilter("")}>全部博主</button>
            {data.available_sources.map((src) => (
              <button key={src.source_id} type="button" className="filter-button" aria-pressed={sourceFilter === src.source_id} onClick={() => setSourceFilter(sourceFilter === src.source_id ? "" : src.source_id)}>
                {src.source_name}
              </button>
            ))}
          </div>
        )}
        <button
          type="button"
          className="filter-button"
          aria-pressed={onlyPredictions}
          onClick={() => setOnlyPredictions((v) => !v)}
        >仅看含研判</button>
      </div>

      {synthesisOpen && (
        <section className="topic-synthesis-banner" aria-label="AI 演变与分歧梳理">
          <div className="topic-synthesis-head">
            <strong>✦ AI 演变与分歧梳理（按需生成）</strong>
            <div className="inline-actions">
              {synthesis && (
                <button type="button" className="text-button" disabled={synthesizing} onClick={() => void handleSynthesize(true)}>
                  {synthesis.is_stale ? "观点已更新 · 重新梳理" : "重新梳理"}
                </button>
              )}
              <button type="button" className="text-button" onClick={() => setSynthesisOpen(false)}>收起</button>
            </div>
          </div>
          {synthesizing && <p className="muted" role="status">正在基于本议题观点与原文证据梳理演变…</p>}
          {synthesisError && <p className="error-message" role="alert">{synthesisError}</p>}
          {synthesis && !synthesizing && (
            <>
              <ul className="topic-synthesis-list">
                {synthesis.items.map((item, idx) => (
                  <li key={`${item.label}-${idx}`}>
                    <strong>【{item.label}】</strong>
                    <span>{item.text}</span>
                    <span className="synthesis-citations">
                      {item.viewpoint_ids.map((vid, cIdx) => {
                        const cid = viewpointToContent.get(vid);
                        if (!cid) return null;
                        return (
                          <button
                            key={vid}
                            type="button"
                            className="text-button synthesis-cite-btn"
                            onClick={() => onSelectContent(cid, vid)}
                          >[证据 {cIdx + 1}]</button>
                        );
                      })}
                    </span>
                  </li>
                ))}
              </ul>
              <p className="ai-label">AI 归纳仅供研究，不合并为统一结论 · 模型：{synthesis.model}</p>
            </>
          )}
        </section>
      )}

      {loading && <p className="state-message" role="status">正在加载议题时间轴…</p>}
      {error && <div className="error-message" role="alert">{error}</div>}

      {!loading && !error && data && data.items.length === 0 && (
        <div className="empty-state">
          <p>当前筛选下暂无视频节点</p>
          <p>你可以调整筛选、点击「回扫历史」，或去「观点池」手动把视频归入此议题。</p>
          <button type="button" className="secondary-button" onClick={onOpenPool}>前往观点池</button>
        </div>
      )}

      {!loading && !error && data && data.items.length > 0 && viewMode === "timeline" && (
        <div className="tl-wrap">
          {groupedByMonth.map(([month, byDay]) => {
            const count = Array.from(byDay.values()).reduce((sum, list) => sum + list.length, 0);
            return (
              <div className="tl-month-block" key={month}>
                <div className="tl-month-divider">
                  <span className="tl-month-label">{month}</span>
                  <span className="muted">{count} 期视频</span>
                </div>
                {Array.from(byDay.entries()).map(([day, nodes]) => {
                  const dotColor = colorForSource(nodes[0].source_id);
                  return (
                    <div className="tl-date-group" key={`${month}-${day}`}>
                      <div className="tl-date-label">{day}</div>
                      <div className="tl-rail-col" aria-hidden="true">
                        <span className="tl-dot" style={{ color: dotColor, background: dotColor }} />
                      </div>
                      <div className="tl-nodes">
                        {nodes.map((node) => renderCompactNode(node, false))}
                      </div>
                    </div>
                  );
                })}
              </div>
            );
          })}
        </div>
      )}

      {!loading && !error && data && data.items.length > 0 && viewMode === "blogger" && (
        <div className="blogger-compare-stack">
          {groupedByBlogger.map((group) => (
            <section className="blogger-section" key={group.sourceId}>
              <div className="blogger-section-head">
                <span className="blogger-section-name">{group.sourceName}</span>
                <span className="muted">{group.items.length} 期视频</span>
              </div>
              <div className="tl-nodes">
                {group.items.map((node) => renderCompactNode(node, true))}
              </div>
            </section>
          ))}
        </div>
      )}

      {!loading && data?.next_cursor && (
        <button
          type="button"
          className="secondary-button load-more"
          onClick={() => void loadMore()}
          disabled={loadingMore}
        >
          {loadingMore ? "正在加载…" : "加载更多"}
        </button>
      )}
    </section>
  );
}
