import type { Source } from "../api/types";

interface SourceSidebarProps {
  sources: Source[];
  selectedSourceId?: string;
  loading: boolean;
  error: string | null;
  onSelect: (sourceId?: string) => void;
  onRetry: () => void;
}

const platformNames: Record<string, string> = {
  youtube: "YouTube",
  bilibili: "B 站",
  wechat: "公众号",
  local: "本地",
};

export function SourceSidebar({
  sources,
  selectedSourceId,
  loading,
  error,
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
      <div className="pane-heading">
        <h2>我的关注</h2>
        <span className="muted">{sources.length} 个来源</span>
      </div>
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
            <div className="source-item" key={source.source_id}>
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
                <span>{platformNames[source.platform] ?? source.platform}</span>
                {!source.enabled && <span>已停用</span>}
              </div>
              {source.last_error && <p className="source-error">{source.last_error}</p>}
            </div>
          ))}
        </section>
      ))}
    </div>
  );
}
