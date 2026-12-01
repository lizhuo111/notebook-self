import { useEffect, useState, type FormEvent } from "react";

import { apiClient } from "../api/client";
import type { PoolAssignmentFilter, PoolVideoItem, PoolVideoPage } from "../api/types";
import { Icon } from "./Icon";

interface ViewpointPoolViewProps {
  selectedContentId?: string;
  refreshKey?: number;
  onSelectContent: (contentId: string) => void;
  onAssignContent: (item: PoolVideoItem) => void;
  onCreateTopic: () => void;
  onCountsLoaded?: (total: number, unassigned: number) => void;
}

function dayLabel(iso: string | null): string {
  if (!iso) return "日期未知";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "日期未知";
  return `${String(d.getMonth() + 1).padStart(2, "0")}/${String(d.getDate()).padStart(2, "0")}`;
}

export function ViewpointPoolView({
  selectedContentId,
  refreshKey = 0,
  onSelectContent,
  onAssignContent,
  onCreateTopic,
  onCountsLoaded,
}: ViewpointPoolViewProps) {
  const [assignment, setAssignment] = useState<PoolAssignmentFilter>("all");
  const [searchDraft, setSearchDraft] = useState("");
  const [query, setQuery] = useState("");
  const [page, setPage] = useState<PoolVideoPage | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError(null);
    apiClient.listPoolVideos({
      assignment,
      ...(query ? { q: query } : {}),
    })
      .then((res) => {
        if (!active) return;
        setPage(res);
        if (!query) onCountsLoaded?.(res.total_count, res.unassigned_count);
      })
      .catch((reason: unknown) => {
        if (active) setError(reason instanceof Error ? reason.message : "观点池加载失败");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => { active = false; };
  }, [assignment, query, refreshKey, onCountsLoaded]);

  function submitSearch(event: FormEvent) {
    event.preventDefault();
    setQuery(searchDraft.trim());
  }

  async function loadMore() {
    if (!page?.next_cursor || loadingMore) return;
    setLoadingMore(true);
    setError(null);
    try {
      const next = await apiClient.listPoolVideos({
        assignment,
        ...(query ? { q: query } : {}),
        cursor: page.next_cursor,
      });
      setPage((current) => {
        if (!current) return next;
        const known = new Set(current.items.map((item) => item.content_id));
        return {
          ...next,
          items: [...current.items, ...next.items.filter((item) => !known.has(item.content_id))],
        };
      });
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "更多观点加载失败");
    } finally {
      setLoadingMore(false);
    }
  }

  return (
    <section className="viewpoint-pool" data-testid="viewpoint-pool" aria-label="观点池">
      <div className="pane-heading timeline-heading">
        <div>
          <p className="eyebrow">VIEWPOINT POOL · 按视频紧凑聚合</p>
          <h2>观点池</h2>
          <p className="muted">所有视频提取的观点完整保留在这里，不预设死板词表；看到有启发的内容可随时归入或新建议题。</p>
        </div>
        <button type="button" className="primary-button" onClick={onCreateTopic}>+ 新建议题</button>
      </div>

      <form className="search-form" role="search" onSubmit={submitSearch}>
        <label className="sr-only" htmlFor="pool-search-input">搜索观点池</label>
        <div className="search-input-wrap">
          <Icon name="search" size={17} />
          <input
            id="pool-search-input"
            type="search"
            placeholder="搜索主观点、视频标题、论点或博主"
            value={searchDraft}
            onChange={(event) => setSearchDraft(event.target.value)}
          />
        </div>
        <button type="submit" className="secondary-button">搜索</button>
      </form>

      <div className="topic-toolbar" role="group" aria-label="按归属状态筛选">
        <div className="filter-options">
          <button type="button" className="filter-button" aria-pressed={assignment === "all"} onClick={() => setAssignment("all")}>
            全部{page ? `（${page.total_count}）` : ""}
          </button>
          <button type="button" className="filter-button" aria-pressed={assignment === "unassigned"} onClick={() => setAssignment("unassigned")}>
            未归议题{page ? `（${page.unassigned_count}）` : ""}
          </button>
          <button type="button" className="filter-button" aria-pressed={assignment === "assigned"} onClick={() => setAssignment("assigned")}>
            已归议题
          </button>
        </div>
      </div>

      {loading && <p className="state-message" role="status">正在读取观点池…</p>}
      {error && <div className="error-message" role="alert">{error}</div>}

      {!loading && !error && page && page.items.length === 0 && (
        <div className="empty-state">
          <p>暂无符合条件的已分析内容</p>
          <p>导入视频或文章并完成观点总结后，会按视频聚合成紧凑卡片出现在这里。</p>
        </div>
      )}

      {!loading && !error && page && page.items.length > 0 && (
        <div className="tl-nodes">
          {page.items.map((item) => (
            <article className={`tl-node ${selectedContentId === item.content_id ? "selected" : ""}`} key={item.content_id}>
              <button type="button" className="tl-node-button" onClick={() => onSelectContent(item.content_id)}>
                <span className="tl-node-main">
                  <span className="tl-headline-row">
                    {item.has_prediction && <span className="tag prediction">研判</span>}
                    <span className="tl-headline">{item.headline}</span>
                  </span>
                  <span className="tl-sub">
                    <span className="tl-blogger-badge">{item.source_name}</span>
                    <span>· {dayLabel(item.published_at)}</span>
                    <span className="tl-video-ref">· 《{item.title}》</span>
                  </span>
                  <span className="entry-labels">
                    <span className="tag">{item.viewpoint_count} 论点</span>
                    {item.topics.map((t) => (
                      <span className="tag topic-tag" key={t.id}>{t.name}</span>
                    ))}
                    {item.topics.length === 0 && <span className="tag">未归议题</span>}
                  </span>
                </span>
              </button>
              <button
                type="button"
                className="secondary-button tl-assign-btn"
                onClick={() => onAssignContent(item)}
              >+ 归入</button>
            </article>
          ))}
        </div>
      )}

      {!loading && page?.next_cursor && (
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
