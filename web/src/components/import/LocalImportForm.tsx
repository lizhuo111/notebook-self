import { useState, type FormEvent } from "react";

import { apiClient } from "../../api/client";
import type { ImportRequestState } from "./useImportRequest";

interface LocalImportFormProps {
  request: ImportRequestState;
}

export function LocalImportForm({ request }: LocalImportFormProps) {
  const [file, setFile] = useState<File | null>(null);
  const [sourceName, setSourceName] = useState("个人材料");
  const [sourceUrl, setSourceUrl] = useState("");
  const [publishedAt, setPublishedAt] = useState("");

  function importLocal(event: FormEvent) {
    event.preventDefault();
    if (!file) {
      request.setError("请选择 UTF-8 编码的 HTML 或文本文件");
      return;
    }
    void request.submit(async () => {
      const body = new FormData();
      body.set("file", file);
      body.set("source_name", sourceName.trim() || "个人材料");
      if (sourceUrl.trim()) body.set("source_url", sourceUrl.trim());
      if (publishedAt) body.set("published_at", new Date(publishedAt).toISOString());
      const result = await apiClient.importLocal(body);
      request.setMessage(`已导入《${result.title}》，观点分析任务已排队；内容仅当前用户可见`);
      request.setNextSteps(["在任务中心查看分析状态，完成后返回“全部更新”阅读文章与观点。"]);
      request.setHasQueuedJobs(true);
    });
  }

  return (
    <form className="import-form" onSubmit={importLocal} aria-busy={request.busy}>
      <label>HTML 或文本文件<input type="file" accept=".html,.htm,.txt,text/html,text/plain" onChange={(event) => setFile(event.target.files?.[0] ?? null)} required /></label>
      <label>个人来源名称<input value={sourceName} onChange={(event) => setSourceName(event.target.value)} required /></label>
      <label>原文链接（可选）<input type="url" value={sourceUrl} onChange={(event) => setSourceUrl(event.target.value)} /></label>
      <label>发布时间（可选）<input type="datetime-local" value={publishedAt} onChange={(event) => setPublishedAt(event.target.value)} /></label>
      <p className="form-note">仅支持 UTF-8。文件为私有内容，只保存清理后的段落与纯文本，不执行 HTML。</p>
      <button type="submit" className="primary-button" disabled={request.busy}>{request.busy ? "正在导入…" : "导入本地文章"}</button>
    </form>
  );
}
