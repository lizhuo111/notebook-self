import { useMemo, useState, type FormEvent } from "react";

import { apiClient } from "../api/client";
import type { Source } from "../api/types";
import { useDialogAccessibility } from "../hooks/useDialogAccessibility";
import { platformName } from "../utils/contentLabels";
import { safeExternalUrl } from "../utils/sourceLinks";
import { validateBloggerUrl } from "../utils/sourceUrl";

export type SourceManagerMode = "add" | "manage";

interface SourceManagerProps {
  sources: Source[];
  initialMode?: SourceManagerMode;
  onClose: () => void;
  onChanged: () => void;
}

function messageFor(reason: unknown) {
  return reason instanceof Error ? reason.message : "操作未完成，请重试";
}

function sourceStatusInfo(source: Source): { tone: "active" | "paused" | "error"; label: string } {
  if (source.last_error) return { tone: "error", label: "同步异常" };
  if (source.syncable === false) return { tone: "paused", label: "仅归档" };
  if (!source.enabled) return { tone: "paused", label: "已暂停" };
  return { tone: "active", label: "自动更新中" };
}

function SourceDetailEditor({
  source,
  existingGroups,
  onChanged,
  onMessage,
  onBack,
}: {
  source: Source;
  existingGroups: string[];
  onChanged: () => void;
  onMessage: (message: string, error?: boolean) => void;
  onBack: () => void;
}) {
  const [alias, setAlias] = useState(source.alias ?? "");
  const [group, setGroup] = useState(source.group_name);
  const [enabled, setEnabled] = useState(source.enabled);
  const [busy, setBusy] = useState(false);
  const canonicalUrl = safeExternalUrl(source.canonical_url);
  const subscriptionId = source.subscription_id;
  const syncable = source.syncable !== false;
  const statusInfo = sourceStatusInfo(source);

  async function save(event: FormEvent) {
    event.preventDefault();
    if (!subscriptionId) return;
    setBusy(true);
    try {
      await apiClient.updateSubscription(subscriptionId, {
        alias: alias.trim() || null,
        group_name: group.trim() || "默认",
        enabled: syncable ? enabled : false,
      });
      onMessage("订阅设置已保存");
      onChanged();
    } catch (reason) {
      onMessage(messageFor(reason), true);
    } finally {
      setBusy(false);
    }
  }

  async function sync() {
    if (!subscriptionId || !syncable) return;
    setBusy(true);
    try {
      await apiClient.syncSubscription(subscriptionId);
      onMessage("同步任务已排队，可在任务中心查看进度");
    } catch (reason) {
      onMessage(messageFor(reason), true);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="sm-detail-body">
      <button type="button" className="text-button sm-mobile-back" onClick={onBack}>
        ← 返回来源列表
      </button>

      <div className="sm-detail-header">
        <div className="sm-detail-title-group">
          <div className="sm-detail-title-row">
            <h3>{source.alias || source.name}</h3>
            <span className={`sm-status-pill sm-status-${statusInfo.tone}`}>{statusInfo.label}</span>
          </div>
          {source.alias && source.alias !== source.name && (
            <p className="muted sm-original-name">原名：{source.name}</p>
          )}
          <div className="sm-meta-row">
            <span>{platformName(source.platform)}</span>
            <span>·</span>
            <span>
              {source.last_synced_at
                ? `上次同步：${new Date(source.last_synced_at).toLocaleString("zh-CN")}`
                : "尚未同步"}
            </span>
            {source.unread_count > 0 && (
              <>
                <span>·</span>
                <span>未读 {source.unread_count} 条</span>
              </>
            )}
          </div>
        </div>
        {canonicalUrl && (
          <a
            className="text-button sm-external-link"
            href={canonicalUrl}
            target="_blank"
            rel="noreferrer noopener"
          >打开博主主页</a>
        )}
      </div>

      {source.last_error && (
        <div className="error-message sm-error-box" role="alert">
          <strong>最近一次同步异常：</strong>
          <span>{source.last_error}</span>
        </div>
      )}

      <form className="source-editor sm-editor-form" onSubmit={save}>
        <label>
          显示名称
          <input
            value={alias}
            onChange={(event) => setAlias(event.target.value)}
            placeholder={source.name}
          />
        </label>
        <label>
          所属分组
          <input
            aria-label={`分组 ${source.name}`}
            list="source-group-options"
            value={group}
            onChange={(event) => setGroup(event.target.value)}
            required
          />
        </label>
        {existingGroups.length > 0 && (
          <div className="sm-group-chips" aria-label="快捷选择分组">
            {existingGroups.map((groupName) => (
              <button
                key={groupName}
                type="button"
                className={`sm-group-chip ${group === groupName ? "active" : ""}`}
                onClick={() => setGroup(groupName)}
              >{groupName}</button>
            ))}
          </div>
        )}
        {syncable ? (
          <label className="checkbox-label sm-checkbox-row">
            <input
              type="checkbox"
              checked={enabled}
              onChange={(event) => setEnabled(event.target.checked)}
              aria-label={`启用 ${source.name}`}
            />
            <span>接收自动更新</span>
          </label>
        ) : (
          <p className="form-note">该来源仅用于归档阅读，不支持自动同步。</p>
        )}
        <div className="inline-actions sm-form-actions">
          <button
            type="submit"
            className="primary-button"
            disabled={busy}
            aria-label={`保存 ${source.name}`}
          >{busy ? "保存中…" : "保存设置"}</button>
          {syncable && (
            <button
              type="button"
              className="secondary-button"
              disabled={busy}
              onClick={() => void sync()}
              aria-label={`同步 ${source.name}`}
            >立即同步</button>
          )}
        </div>
      </form>
    </div>
  );
}

export function SourceManager({ sources, initialMode, onClose, onChanged }: SourceManagerProps) {
  const subscribedSources = useMemo(
    () => sources.filter((source) => source.subscription_id !== null && source.subscribed !== false),
    [sources],
  );
  const existingGroups = useMemo(() => {
    const names = Array.from(new Set(subscribedSources.map((item) => item.group_name || "默认")));
    if (!names.includes("默认")) names.push("默认");
    return names;
  }, [subscribedSources]);

  const defaultSelectedId = initialMode === "add" || subscribedSources.length === 0
    ? null
    : subscribedSources[0].source_id;

  const [selectedSourceId, setSelectedSourceId] = useState<string | null>(defaultSelectedId);
  const [mobilePane, setMobilePane] = useState<"list" | "detail">(
    initialMode === "add" || subscribedSources.length === 0 ? "detail" : "list",
  );
  const [search, setSearch] = useState("");
  const [collapsedGroups, setCollapsedGroups] = useState<Record<string, boolean>>({});

  const [url, setUrl] = useState("");
  const [group, setGroup] = useState("默认");
  const [lookbackDays, setLookbackDays] = useState(7);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState(false);
  const [urlError, setUrlError] = useState<string | null>(null);
  const { dialogRef, onKeyDown } = useDialogAccessibility(onClose);

  const selectedSource = useMemo(
    () => (selectedSourceId ? subscribedSources.find((item) => item.source_id === selectedSourceId) ?? null : null),
    [selectedSourceId, subscribedSources],
  );
  const isAddMode = selectedSource === null;

  const groupedSources = useMemo(() => {
    const query = search.trim().toLowerCase();
    const filtered = query
      ? subscribedSources.filter((item) => {
          const display = (item.alias || item.name).toLowerCase();
          return (
            display.includes(query)
            || item.name.toLowerCase().includes(query)
            || item.group_name.toLowerCase().includes(query)
            || platformName(item.platform).toLowerCase().includes(query)
          );
        })
      : subscribedSources;

    const map = new Map<string, Source[]>();
    for (const item of filtered) {
      const key = item.group_name || "默认";
      const list = map.get(key) ?? [];
      list.push(item);
      map.set(key, list);
    }
    return Array.from(map.entries());
  }, [subscribedSources, search]);

  function report(text: string, isError = false) {
    setMessage(text || null);
    setError(isError);
  }

  function selectSource(sourceId: string) {
    setSelectedSourceId(sourceId);
    setMobilePane("detail");
    setMessage(null);
    setUrlError(null);
  }

  function openAddMode() {
    setSelectedSourceId(null);
    setMobilePane("detail");
    setMessage(null);
    setUrlError(null);
  }

  function toggleGroup(groupName: string) {
    setCollapsedGroups((current) => ({ ...current, [groupName]: !current[groupName] }));
  }

  async function subscribe(event: FormEvent) {
    event.preventDefault();
    const validationError = validateBloggerUrl(url);
    if (validationError) {
      setUrlError(validationError);
      report("");
      return;
    }
    setUrlError(null);
    setBusy(true);
    report("");
    try {
      await apiClient.subscribeSource(url.trim(), group.trim() || "默认", lookbackDays);
      setUrl("");
      report(`已添加来源，最近 ${lookbackDays} 天内容的发现任务已排队，可在任务中心查看进度`);
      onChanged();
    } catch (reason) {
      report(messageFor(reason), true);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="dialog-backdrop">
      <section
        className="dialog source-manager"
        role="dialog"
        aria-modal="true"
        aria-labelledby="source-manager-title"
        ref={dialogRef}
        tabIndex={-1}
        onKeyDown={onKeyDown}
      >
        <div className="dialog-heading sm-dialog-heading">
          <div>
            <p className="eyebrow">订阅与同步</p>
            <h2 id="source-manager-title">来源管理</h2>
          </div>
          <button type="button" className="text-button" onClick={onClose} aria-label="关闭来源管理">关闭</button>
        </div>

        <datalist id="source-group-options">
          {existingGroups.map((groupName) => (
            <option key={groupName} value={groupName} />
          ))}
        </datalist>

        <div className={`sm-layout sm-mobile-${mobilePane}`}>
          <aside className="sm-nav" aria-label="来源分组导航">
            <button
              type="button"
              className={`sm-add-trigger ${isAddMode ? "selected" : ""}`}
              aria-pressed={isAddMode}
              onClick={openAddMode}
            >+ 关注新博主</button>

            {subscribedSources.length >= 4 && (
              <input
                type="search"
                className="sm-search"
                value={search}
                onChange={(event) => setSearch(event.target.value)}
                placeholder="搜索博主或分组…"
                aria-label="搜索已关注博主"
              />
            )}

            <div className="sm-group-tree">
              {subscribedSources.length === 0 ? (
                <p className="muted sm-empty-nav">尚未关注博主，可在右侧添加来源主页。</p>
              ) : groupedSources.length === 0 ? (
                <p className="muted sm-empty-nav">未找到匹配的博主。</p>
              ) : (
                groupedSources.map(([groupName, items]) => {
                  const collapsed = Boolean(collapsedGroups[groupName]);
                  return (
                    <section className="sm-group" key={groupName} aria-label={`分组 ${groupName}`}>
                      <button
                        type="button"
                        className="sm-group-toggle"
                        aria-expanded={!collapsed}
                        onClick={() => toggleGroup(groupName)}
                      >
                        <span className="sm-group-chevron" aria-hidden="true">{collapsed ? "▸" : "▾"}</span>
                        <span className="sm-group-name">{groupName}</span>
                        <span className="sm-group-count">{items.length}</span>
                      </button>
                      {!collapsed && (
                        <ul className="sm-source-list">
                          {items.map((item) => {
                            const statusInfo = sourceStatusInfo(item);
                            const isSelected = selectedSource?.source_id === item.source_id;
                            return (
                              <li key={item.source_id}>
                                <button
                                  type="button"
                                  className={`sm-source-item ${isSelected ? "selected" : ""}`}
                                  aria-current={isSelected ? "true" : undefined}
                                  onClick={() => selectSource(item.source_id)}
                                >
                                  <span
                                    className={`sm-status-dot sm-dot-${statusInfo.tone}`}
                                    title={statusInfo.label}
                                    aria-hidden="true"
                                  />
                                  <span className="sm-source-label">{item.alias || item.name}</span>
                                  <span className="sm-platform-tag">{platformName(item.platform)}</span>
                                </button>
                              </li>
                            );
                          })}
                        </ul>
                      )}
                    </section>
                  );
                })
              )}
            </div>
          </aside>

          <div className="sm-detail" aria-label="来源详情与操作">
            {message && (error
              ? <div className="error-message sm-feedback" role="alert">{message}</div>
              : <p className="success-message sm-feedback" role="status">{message}</p>)}

            {isAddMode ? (
              <div className="sm-detail-body">
                {subscribedSources.length > 0 && (
                  <button
                    type="button"
                    className="text-button sm-mobile-back"
                    onClick={() => setMobilePane("list")}
                  >← 返回来源列表</button>
                )}
                <div className="sm-add-header">
                  <h3>关注新博主</h3>
                  <p className="muted">添加主页后将自动发现近期内容，后续同步沿用所选范围。</p>
                </div>
                <form className="subscribe-form sm-subscribe-form" onSubmit={subscribe} noValidate>
                  <label>
                    博主主页链接
                    <input
                      type="url"
                      value={url}
                      onChange={(event) => {
                        setUrl(event.target.value);
                        setUrlError(null);
                      }}
                      placeholder="YouTube、B 站或知乎 people/org 主页"
                      required
                      inputMode="url"
                      autoComplete="url"
                      spellCheck={false}
                      data-autofocus
                      aria-invalid={Boolean(urlError)}
                      aria-describedby={`source-url-help${urlError ? " source-url-error" : ""}`}
                    />
                  </label>
                  <label>
                    分组
                    <input
                      list="source-group-options"
                      value={group}
                      onChange={(event) => setGroup(event.target.value)}
                      required
                    />
                  </label>
                  <label>
                    回溯范围
                    <select value={lookbackDays} onChange={(event) => setLookbackDays(Number(event.target.value))}>
                      {[7, 30, 90, 365].map((days) => <option key={days} value={days}>最近 {days} 天</option>)}
                    </select>
                  </label>
                  {existingGroups.length > 1 && (
                    <div className="sm-group-chips sm-group-chips-full" aria-label="快捷选择分组">
                      {existingGroups.map((groupName) => (
                        <button
                          key={groupName}
                          type="button"
                          className={`sm-group-chip ${group === groupName ? "active" : ""}`}
                          onClick={() => setGroup(groupName)}
                        >{groupName}</button>
                      ))}
                    </div>
                  )}
                  <div className="sm-form-actions sm-subscribe-submit">
                    <button type="submit" className="primary-button" disabled={busy}>
                      {busy ? "正在添加…" : "关注博主"}
                    </button>
                  </div>
                </form>
                <p className="form-note" id="source-url-help">
                  支持 YouTube 频道、B 站空间，以及知乎 people/org 主页。后续同步沿用所选范围；历史内容不会计入今日简报。
                </p>
                {urlError && <p className="field-error" id="source-url-error" role="alert">{urlError}</p>}
              </div>
            ) : (
              <SourceDetailEditor
                key={selectedSource.source_id}
                source={selectedSource}
                existingGroups={existingGroups}
                onChanged={onChanged}
                onMessage={report}
                onBack={() => setMobilePane("list")}
              />
            )}
          </div>
        </div>
      </section>
    </div>
  );
}
