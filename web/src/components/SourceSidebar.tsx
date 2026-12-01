import type { Source } from "../api/types";
import { platformName } from "../utils/contentLabels";

interface SourceSidebarProps {
  sources: Source[];
  selectedSourceId?: string;
  loading: boolean;
  error: string | null;
  showAllUpdates?: boolean;
  onSelect: (sourceId?: string) => void;
  onRetry: () => void;
}

export function SourceSidebar({
  sources,
  selectedSourceId,
  loading,
  error,
  showAllUpdates = true,
  onSelect,
  onRetry,
}: SourceSidebarProps) {
  const groups = new Map<string, Source[]>();
  for (const source of sources) {
    const items = groups.get(source.group_name) ?? [];
    items.push(source);
    groups.set(source.group_name, items);
  }
  const unread = sources.reduce((total, source) => total + source.unread_count, 0);

  return (
    <div className="sidebar-inner">
      <div className="pane-heading sidebar-heading">
        <div><p className="eyebrow">资源供给</p><h2>博主池</h2></div>
        <span className="source-total">{sources.length}</span>
      </div>
      {showAllUpdates && (
        <button
          className={`source-row ${selectedSourceId === undefined ? "selected" : ""}`}
          type="button"
          aria-label="全部更新"
          aria-pressed={selectedSourceId === undefined}
          onClick={() => onSelect()}
        >
          <span className="source-avatar">全</span>
          <span>全部更新</span>
          {unread > 0 && <span className="count">{unread}</span>}
        </button>
      )}
      {loading && <p className="state-message" role="status">正在加载来源…</p>}
      {error && (
        <div className="error-message" role="alert">
          <p>{error}</p>
          <button type="button" className="text-button" onClick={onRetry}>重试</button>
        </div>
      )}
      {!loading && !error && sources.length === 0 && (
        <p className="state-message">尚未关注博主。添加主页后，更新会出现在这里。</p>
      )}
      {Array.from(groups, ([group, items]) => (
        <section className="source-group" key={group} aria-label={group}>
          <h3>{group}</h3>
          {items.map((source) => (
            <div className={`source-item platform-${source.platform}`} key={source.source_id}>
              <button
                type="button"
                className={`source-row ${selectedSourceId === source.source_id ? "selected" : ""}`}
                aria-label={source.alias || source.name}
                aria-pressed={selectedSourceId === source.source_id}
                onClick={() => onSelect(source.source_id)}
              >
                <span className="source-avatar">{(source.alias || source.name).slice(0, 1)}</span>
                <span className="source-name">{source.alias || source.name}</span>
                {source.unread_count > 0 && <span className="count">{source.unread_count}</span>}
              </button>
              <div className="source-meta">
                <span>{platformName(source.platform)}</span>
                {source.subscribed === false ? <span>导入来源</span> : !source.enabled && <span>已停用</span>}
              </div>
              {source.last_error && <p className="source-error">{source.last_error}</p>}
            </div>
          ))}
        </section>
      ))}
    </div>
  );
}
