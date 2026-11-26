import { useState, type FormEvent } from "react";

import { apiClient } from "../api/client";
import type { Source } from "../api/types";
import { safeExternalUrl } from "../utils/sourceLinks";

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

  async function save(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    try {
      await apiClient.updateSubscription(source.subscription_id, {
        alias: alias.trim() || null,
        group_name: group.trim() || "默认",
        enabled,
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
    setBusy(true);
    try {
      await apiClient.syncSubscription(source.subscription_id);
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
      <label className="checkbox-label">
        <input type="checkbox" checked={enabled} onChange={(event) => setEnabled(event.target.checked)} aria-label={`启用 ${source.name}`} />
        接收自动更新
      </label>
      <div className="inline-actions">
        <button type="submit" className="secondary-button" disabled={busy} aria-label={`保存 ${source.name}`}>保存设置</button>
        <button type="button" className="text-button" disabled={busy} onClick={sync} aria-label={`同步 ${source.name}`}>立即同步</button>
      </div>
      {source.last_error && <p className="source-error">{source.last_error}</p>}
    </form>
  );
}

export function SourceManager({ sources, onClose, onChanged }: SourceManagerProps) {
  const [url, setUrl] = useState("");
  const [group, setGroup] = useState("默认");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState(false);

  function report(text: string, isError = false) {
    setMessage(text);
    setError(isError);
  }

  async function subscribe(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    report("");
    try {
      await apiClient.subscribeSource(url.trim(), group.trim() || "默认");
      setUrl("");
      report("已添加来源，365 天内容发现任务已排队");
      onChanged();
    } catch (reason) {
      report(messageFor(reason), true);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="dialog-backdrop">
      <section className="dialog source-manager" role="dialog" aria-modal="true" aria-label="来源管理" onKeyDown={(event) => {
        if (event.key === "Escape") onClose();
      }}>
        <div className="dialog-heading"><div><p className="eyebrow">订阅与同步</p><h2>来源管理</h2></div><button type="button" className="text-button" onClick={onClose} aria-label="关闭来源管理">关闭</button></div>
        <form className="subscribe-form" onSubmit={subscribe}>
          <label>博主主页链接<input type="url" value={url} onChange={(event) => setUrl(event.target.value)} placeholder="YouTube 或 B 站主页" required /></label>
          <label>分组<input value={group} onChange={(event) => setGroup(event.target.value)} required /></label>
          <button type="submit" className="primary-button" disabled={busy}>关注博主</button>
        </form>
        <p className="form-note">首次添加将回溯最近 365 天的内容；历史内容不会计入今日简报。</p>
        {message && (error
          ? <div className="error-message" role="alert">{message}</div>
          : <p className="success-message" role="status">{message}</p>)}
        <div className="source-editors">
          {sources.map((source) => <SourceEditor key={source.source_id} source={source} onChanged={onChanged} onMessage={report} />)}
          {sources.length === 0 && <p className="muted">添加来源后，可在这里修改分组、暂停更新或手动同步。</p>}
        </div>
      </section>
    </div>
  );
}
