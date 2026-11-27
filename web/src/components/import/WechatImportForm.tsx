import { useState, type FormEvent } from "react";

import { apiClient } from "../../api/client";
import type { WechatImportResult } from "../../api/types";
import type { ImportRequestState } from "./useImportRequest";

interface WechatImportFormProps {
  request: ImportRequestState;
}

export function WechatImportForm({ request }: WechatImportFormProps) {
  const [urls, setUrls] = useState("");
  const [results, setResults] = useState<WechatImportResult[]>([]);

  function importWechat(event: FormEvent) {
    event.preventDefault();
    const batch = urls.split(/\r?\n/).map((value) => value.trim()).filter(Boolean);
    if (batch.length === 0) {
      request.setError("请至少填写一个公众号文章链接");
      return;
    }
    setResults([]);
    void request.submit(async () => {
      const importedResults = await apiClient.importWechat(batch);
      setResults(importedResults);
      const importedCount = importedResults.filter((result) => result.content).length;
      const failedCount = importedResults.length - importedCount;
      if (importedCount > 0) {
        request.setMessage(`已导入 ${importedCount} 篇文章${failedCount > 0 ? `，${failedCount} 篇失败` : ""}；成功内容的观点分析任务已排队`);
        request.setNextSteps(["在任务中心查看分析状态，完成后返回“全部更新”阅读文章与观点。"]);
        request.setHasQueuedJobs(true);
      }
    });
  }

  return (
    <>
      <form className="import-form" onSubmit={importWechat} aria-busy={request.busy}>
        <label>文章链接，每行一个<textarea value={urls} onChange={(event) => setUrls(event.target.value)} rows={6} placeholder="https://mp.weixin.qq.com/s/…" required /></label>
        <p className="form-note">公开文章按链接去重。部分失败不会影响同一批次中的其他文章。</p>
        <button type="submit" className="primary-button" disabled={request.busy}>{request.busy ? "正在导入…" : "批量导入"}</button>
      </form>
      {results.length > 0 && <ul className="import-results">{results.map((result) => (
        <li key={result.url}>
          <span className="import-url">{result.url}</span>
          {result.content
            ? <span>已导入《{result.content.title}》</span>
            : <><strong className="source-error">导入失败</strong><span className="source-error">{result.error}</span></>}
        </li>
      ))}</ul>}
    </>
  );
}
