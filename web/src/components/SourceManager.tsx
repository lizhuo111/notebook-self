import { useState, type FormEvent } from "react";

import { apiClient } from "../api/client";
import type { Source } from "../api/types";
import { useDialogAccessibility } from "../hooks/useDialogAccessibility";
import { safeExternalUrl } from "../utils/sourceLinks";
import { validateBloggerUrl } from "../utils/sourceUrl";

interface SourceManagerProps {
  sources: Source[];
  onClose: () => void;
  onChanged: () => void;
}

function messageFor(reason: unknown) {
  return reason instanceof Error ? reason.message : "操作未完成，请重试";
}

function SourceEditor({ source, onChanged, onMessage }: {
  source: Source;
  onChanged: () => void;
  onMessage: (message: string, error?: boolean) => void;
}) {
  const [alias, setAlias] = useState(source.alias ?? "");
  const [group, setGroup] = useState(source.group_name);
  const [enabled, setEnabled] = useState(source.enabled);
  const [busy, setBusy] = useState(false);
  const canonicalUrl = safeExternalUrl(source.canonical_url);

  const subscriptionId = source.subscription_id;
  const syncable = source.syncable !== false;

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
      onMessage("订阅已保存");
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
    <form className="source-editor" onSubmit={save}>
      <h3>{source.name}</h3>
      {canonicalUrl && <a href={canonicalUrl} target="_blank" rel="noreferrer noopener">打开博主主页</a>}
      <label>显示名称<input value={alias} onChange={(event) => setAlias(event.target.value)} placeholder={source.name} /></label>
      <label>所属分组<input aria-label={`分组 ${source.name}`} value={group} onChange={(event) => setGroup(event.target.value)} required /></label>
      {syncable ? (
        <label className="checkbox-label">
          <input type="checkbox" checked={enabled} onChange={(event) => setEnabled(event.target.checked)} aria-label={`启用 ${source.name}`} />
          接收自动更新
        </label>
      ) : (
        <p className="form-note">该来源仅用于归档阅读，不支持自动同步。</p>
      )}
      <div className="inline-actions">
        <button type="submit" className="secondary-button" disabled={busy} aria-label={`保存 ${source.name}`}>保存设置</button>
        {syncable && (
          <button type="button" className="text-button" disabled={busy} onClick={sync} aria-label={`同步 ${source.name}`}>立即同步</button>
        )}
      </div>
      {source.last_error && <p className="source-error">{source.last_error}</p>}
    </form>
  );
}

export function SourceManager({ sources, onClose, onChanged }: SourceManagerProps) {
  const [url, setUrl] = useState("");
  const [group, setGroup] = useState("默认");
  const [lookbackDays, setLookbackDays] = useState(365);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState(false);
  const [urlError, setUrlError] = useState<string | null>(null);
  const { dialogRef, onKeyDown } = useDialogAccessibility(onClose);

  function report(text: string, isError = false) {
    setMessage(text);
    setError(isError);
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
        <div className="dialog-heading"><div><p className="eyebrow">订阅与同步</p><h2 id="source-manager-title">来源管理</h2></div><button type="button" className="text-button" onClick={onClose} aria-label="关闭来源管理">关闭</button></div>
        <form className="subscribe-form" onSubmit={subscribe} noValidate>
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
          <label>分组<input value={group} onChange={(event) => setGroup(event.target.value)} required /></label>
          <label>
            回溯范围
            <select value={lookbackDays} onChange={(event) => setLookbackDays(Number(event.target.value))}>
              {[7, 30, 90, 365].map((days) => <option key={days} value={days}>最近 {days} 天</option>)}
            </select>
          </label>
          <button type="submit" className="primary-button" disabled={busy}>{busy ? "正在添加…" : "关注博主"}</button>
        </form>
        <p className="form-note" id="source-url-help">支持 YouTube 频道、B 站空间，以及知乎 people/org 主页。后续同步沿用所选范围；历史内容不会计入今日简报。</p>
        {urlError && <p className="field-error" id="source-url-error" role="alert">{urlError}</p>}
        {message && (error
          ? <div className="error-message" role="alert">{message}</div>
          : <p className="success-message" role="status">{message}</p>)}
        <div className="source-editors">
          {sources
            .filter((source) => source.subscription_id !== null && source.subscribed !== false)
            .map((source) => <SourceEditor key={source.source_id} source={source} onChanged={onChanged} onMessage={report} />)}
          {sources.every((source) => source.subscription_id === null || source.subscribed === false) && (
            <p className="muted">添加来源后，可在这里修改分组、暂停更新或手动同步。</p>
          )}
        </div>
      </section>
    </div>
  );
}
