import { useState, type FormEvent } from "react";

import { apiClient } from "../api/client";
import type { WechatImportResult } from "../api/types";

type ImportKind = "video" | "wechat" | "local";

interface ImportDialogProps {
  onClose: () => void;
  onImported: () => void;
}

export function ImportDialog({ onClose, onImported }: ImportDialogProps) {
  const [kind, setKind] = useState<ImportKind>("video");
  const [url, setUrl] = useState("");
  const [urls, setUrls] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [sourceName, setSourceName] = useState("个人材料");
  const [sourceUrl, setSourceUrl] = useState("");
  const [publishedAt, setPublishedAt] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [results, setResults] = useState<WechatImportResult[]>([]);

  async function submit(task: () => Promise<void>) {
    setBusy(true);
    setError(null);
    setMessage(null);
    setResults([]);
    try {
      await task();
      onImported();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "导入失败，请重试");
    } finally {
      setBusy(false);
    }
  }

  function importVideo(event: FormEvent) {
    event.preventDefault();
    void submit(async () => {
      const result = await apiClient.importVideo(url.trim());
      setMessage(`已导入《${result.title}》，下载、转写与分析任务将按顺序处理`);
    });
  }

  function importWechat(event: FormEvent) {
    event.preventDefault();
    const batch = urls.split(/\r?\n/).map((value) => value.trim()).filter(Boolean);
    if (batch.length === 0) {
      setError("请至少填写一个公众号文章链接");
      return;
    }
    void submit(async () => {
      setResults(await apiClient.importWechat(batch));
    });
  }

  function importLocal(event: FormEvent) {
    event.preventDefault();
    if (!file) {
      setError("请选择 UTF-8 编码的 HTML 或文本文件");
      return;
    }
    void submit(async () => {
      const body = new FormData();
      body.set("file", file);
      body.set("source_name", sourceName.trim() || "个人材料");
      if (sourceUrl.trim()) body.set("source_url", sourceUrl.trim());
      if (publishedAt) body.set("published_at", new Date(publishedAt).toISOString());
      const result = await apiClient.importLocal(body);
      setMessage(`已导入《${result.title}》，作为仅当前用户可见的私有内容`);
    });
  }

  return (
    <div className="dialog-backdrop">
      <section className="dialog" role="dialog" aria-modal="true" aria-label="导入内容" onKeyDown={(event) => {
        if (event.key === "Escape") onClose();
      }}>
        <div className="dialog-heading"><div><p className="eyebrow">添加到研究台</p><h2>导入内容</h2></div><button type="button" className="text-button" onClick={onClose} aria-label="关闭导入">关闭</button></div>
        <div className="import-tabs" role="tablist" aria-label="导入类型">
          {([ ["video", "单个视频"], ["wechat", "公众号文章"], ["local", "本地文章"] ] as const).map(([value, label]) => (
            <button key={value} type="button" role="tab" id={`tab-${value}`} aria-selected={kind === value} onClick={() => {
              setKind(value);
              setError(null);
              setMessage(null);
              setResults([]);
            }}>{label}</button>
          ))}
        </div>
        <div role="tabpanel" id={`panel-${kind}`} aria-labelledby={`tab-${kind}`}>
          {kind === "video" && (
            <form className="import-form" onSubmit={importVideo}>
              <label>视频链接<input type="url" value={url} onChange={(event) => setUrl(event.target.value)} placeholder="YouTube 或 B 站视频地址" required /></label>
              <button type="submit" className="primary-button" disabled={busy}>导入视频</button>
            </form>
          )}
          {kind === "wechat" && (
            <form className="import-form" onSubmit={importWechat}>
              <label>文章链接，每行一个<textarea value={urls} onChange={(event) => setUrls(event.target.value)} rows={6} placeholder="https://mp.weixin.qq.com/s/…" required /></label>
              <p className="form-note">公开文章按链接去重。部分失败不会影响同一批次中的其他文章。</p>
              <button type="submit" className="primary-button" disabled={busy}>批量导入</button>
            </form>
          )}
          {kind === "local" && (
            <form className="import-form" onSubmit={importLocal}>
              <label>HTML 或文本文件<input type="file" accept=".html,.htm,.txt,text/html,text/plain" onChange={(event) => setFile(event.target.files?.[0] ?? null)} required /></label>
              <label>个人来源名称<input value={sourceName} onChange={(event) => setSourceName(event.target.value)} required /></label>
              <label>原文链接（可选）<input type="url" value={sourceUrl} onChange={(event) => setSourceUrl(event.target.value)} /></label>
              <label>发布时间（可选）<input type="datetime-local" value={publishedAt} onChange={(event) => setPublishedAt(event.target.value)} /></label>
              <p className="form-note">仅支持 UTF-8。文件为私有内容，只保存清理后的段落与纯文本，不执行 HTML。</p>
              <button type="submit" className="primary-button" disabled={busy}>导入本地文章</button>
            </form>
          )}
        </div>
        {message && <p className="success-message" role="status">{message}</p>}
        {error && <div className="error-message" role="alert">{error}</div>}
        {results.length > 0 && <ul className="import-results">{results.map((result) => (
          <li key={result.url}>
            <span className="import-url">{result.url}</span>
            {result.content ? <span>已导入《{result.content.title}》</span> : <span className="source-error">{result.error}</span>}
          </li>
        ))}</ul>}
      </section>
    </div>
  );
}
