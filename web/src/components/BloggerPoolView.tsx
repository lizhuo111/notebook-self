import type { Content, ResearchTopic, Source } from "../api/types";
import { platformName } from "../utils/contentLabels";

interface BloggerPoolViewProps {
  source: Source;
  items: Content[];
  topics: ResearchTopic[];
  loading: boolean;
  loadingMore: boolean;
  error: string | null;
  nextCursor: string | null;
  selectedId?: string;
  onSelect: (contentId: string) => void;
  onAssignContent?: (item: Content) => void;
  onOpenHistoryRange?: () => void;
  onSync?: () => void;
  syncing?: boolean;
  onLoadMore: () => void;
}

function dayLabel(iso: string | null): string {
  if (!iso) return "日期未知";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "日期未知";
  return `${String(d.getMonth() + 1).padStart(2, "0")}/${String(d.getDate()).padStart(2, "0")}`;
}

export function BloggerPoolView({
  source,
  items,
  topics,
  loading,
  loadingMore,
  error,
  nextCursor,
  selectedId,
  onSelect,
  onAssignContent,
  onOpenHistoryRange,
  onSync,
  syncing = false,
  onLoadMore,
}: BloggerPoolViewProps) {
  const topicNameById = new Map(topics.map((t) => [t.id, t.name]));

  return (
    <section className="blogger-pool" data-testid="blogger-pool" aria-label="博主资源池">
      <div className="source-profile">
        <div className="source-profile-heading">
          <div>
            <p className="eyebrow">博主资源池 · {platformName(source.platform)} · {source.group_name}</p>
            <h2>{source.alias || source.name}</h2>
            <p className="muted">展示该博主全部视频与文章卡片（含未归入任何议题与处理中的内容）。</p>
          </div>
          <div className="inline-actions">
            {onOpenHistoryRange && source.syncable !== false && (
              <button type="button" className="secondary-button" onClick={onOpenHistoryRange}>
                按时间选段分析历史
              </button>
            )}
            {onSync && source.syncable !== false && source.subscription_id && (
              <button type="button" className="text-button" disabled={syncing} onClick={onSync}>
                {syncing ? "同步中…" : "立即同步"}
              </button>
            )}
          </div>
        </div>
        {source.last_error && <p className="source-error">{source.last_error}</p>}
      </div>

      {loading && <p className="state-message" role="status">正在加载该博主内容…</p>}
      {error && <div className="error-message" role="alert">{error}</div>}
      {!loading && !error && items.length === 0 && (
        <div className="empty-state">
          <p>该博主暂无已拉取内容</p>
          <p>可点击右上角「按时间选段分析历史」或「立即同步」拉取视频。</p>
        </div>
      )}

      {!loading && !error && items.length > 0 && (
        <div className="tl-nodes">
          {items.map((item) => {
            const takeaway = item.core_takeaway
              || item.viewpoints[0]?.topic_label
              || (item.active_job_stage
                ? "后台处理中，完成后自动进入观点池"
                : item.summary?.slice(0, 70) || "尚未生成观点摘要");
            const itemTopicIds = item.topic_ids ?? [];
            const isSelected = selectedId === item.id;
            return (
              <article className={`tl-node ${isSelected ? "selected" : ""}`} key={item.id}>
                <button type="button" className="tl-node-button" onClick={() => onSelect(item.id)}>
                  <span className="tl-node-main">
                    <span className="tl-headline-row">
                      {item.unread && <span className="unread-dot" aria-hidden="true" />}
                      <span className="tl-headline">{item.title}</span>
                    </span>
                    <span className="tl-sub">
                      <span>{dayLabel(item.published_at)}</span>
                      <span className="tl-video-ref">· {takeaway}</span>
                    </span>
                    <span className="entry-labels">
                      {item.active_job_stage ? (
                        <span className="tag status-pending">
                          ● {item.active_job_stage}
                          {typeof item.active_job_progress === "number" ? ` ${item.active_job_progress}%` : "…"}
                        </span>
                      ) : (
                        <span className="tag">{item.viewpoints.length} 论点</span>
                      )}
                      {itemTopicIds.map((tid) => {
                        const name = topicNameById.get(tid);
                        return name ? <span className="tag topic-tag" key={tid}>{name}</span> : null;
                      })}
                      {!item.active_job_stage && itemTopicIds.length === 0 && item.viewpoints.length > 0 && (
                        <span className="tag">未归议题</span>
                      )}
                    </span>
                  </span>
                </button>
                {onAssignContent && !item.active_job_stage && (
                  <button
                    type="button"
                    className="secondary-button tl-assign-btn"
                    onClick={() => onAssignContent(item)}
                  >+ 归入</button>
                )}
              </article>
            );
          })}
        </div>
      )}

      {nextCursor && (
        <button type="button" className="secondary-button load-more" onClick={onLoadMore} disabled={loadingMore}>
          {loadingMore ? "正在加载…" : "加载更多"}
        </button>
      )}
    </section>
  );
}
