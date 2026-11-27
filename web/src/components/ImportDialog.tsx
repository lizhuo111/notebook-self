import { useState, type FormEvent, type KeyboardEvent } from "react";

import { apiClient } from "../api/client";
import type { ASRProvider, WechatImportResult } from "../api/types";
import { useDialogAccessibility } from "../hooks/useDialogAccessibility";
import { useSetupStatus } from "../hooks/useSetupStatus";
import { validateZhihuAnswerUrl } from "../utils/sourceUrl";
import { validateVideoUrl } from "../utils/videoUrl";

type ImportKind = "video" | "wechat" | "zhihu" | "local";
type ZhihuImportMode = "blogger" | "answer";
type ASRSelection = "default" | ASRProvider;

const providerLabels: Record<ASRProvider, string> = {
  local: "本地 FunASR",
  openai: "网络 ASR",
};

const importTabs = [
  ["video", "单个视频"],
  ["wechat", "公众号文章"],
  ["zhihu", "知乎回答"],
  ["local", "本地文章"],
] as const;

function validateZhihuBloggerName(value: string) {
  const name = value.trim();
  if (!name) return "请输入知乎博主名字";
  if (Array.from(name).length > 80) return "知乎博主名字不能超过 80 个字符";
  return null;
}

const availabilityLabels: Record<string, string> = {
  available: "可下载",
  unavailable: "不可用",
  private: "私有视频",
  live: "直播中",
  upcoming: "尚未开播",
  non_video: "非视频内容",
  unknown: "状态未知",
  unknown_date: "发布日期待确认",
};

interface ImportDialogProps {
  onClose: () => void;
  onImported: () => void;
  onShowJobs: () => void;
}

export function ImportDialog({ onClose, onImported, onShowJobs }: ImportDialogProps) {
  const [kind, setKind] = useState<ImportKind>("video");
  const [provider, setProvider] = useState<ASRSelection>("default");
  const [url, setUrl] = useState("");
  const [zhihuMode, setZhihuMode] = useState<ZhihuImportMode>("blogger");
  const [zhihuName, setZhihuName] = useState("");
  const [zhihuUrl, setZhihuUrl] = useState("");
  const [zhihuErrors, setZhihuErrors] = useState<Array<{ url: string; error: string }>>([]);
  const [urls, setUrls] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [sourceName, setSourceName] = useState("个人材料");
  const [sourceUrl, setSourceUrl] = useState("");
  const [publishedAt, setPublishedAt] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [nextSteps, setNextSteps] = useState<string[]>([]);
  const [hasQueuedJobs, setHasQueuedJobs] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [urlError, setUrlError] = useState<string | null>(null);
  const [zhihuNameError, setZhihuNameError] = useState<string | null>(null);
  const [results, setResults] = useState<WechatImportResult[]>([]);
  const { dialogRef, onKeyDown } = useDialogAccessibility(onClose);
  const { setup, loading: setupLoading, error: setupError } = useSetupStatus();
  const effectiveProvider = provider === "default" ? setup?.asr.default_provider : provider;
  const selectedProviderReady = setup === null || (provider === "default"
    ? setup.asr.default_provider_ready
    : provider === "local" ? setup.asr.local.ready : setup.asr.openai.configured);
  const selectedProviderName = provider === "default"
    ? setup ? providerLabels[setup.asr.default_provider as ASRProvider] ?? setup.asr.default_provider : "服务端默认"
    : providerLabels[provider];
  let providerHint = "正在读取运行环境，以确认转写方式是否就绪。";
  if (setupError) {
    providerHint = `${setupError}；${setup ? "当前按上次读取结果显示就绪状态" : "仍可跟随服务端默认导入，实际可用性由后端校验"}。`;
  } else if (setup) {
    providerHint = selectedProviderReady
      ? `${provider === "default" ? `跟随默认：${selectedProviderName}。` : ""}配置检查已通过，但尚未测试实际转写或连接。`
      : `${selectedProviderName} 未就绪，请在“设置 / 运行环境”查看建议，或选择其他已就绪方式。`;
  } else if (!setupLoading) {
    providerHint = "暂时无法读取运行环境，实际可用性由后端校验。";
  }

  function clearFeedback() {
    setError(null);
    setUrlError(null);
    setZhihuNameError(null);
    setMessage(null);
    setNextSteps([]);
    setHasQueuedJobs(false);
    setResults([]);
    setZhihuErrors([]);
  }

  async function submit(task: () => Promise<boolean | void>) {
    setBusy(true);
    clearFeedback();
    try {
      const imported = await task();
      if (imported !== false) onImported();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "导入失败，请重试");
    } finally {
      setBusy(false);
    }
  }

  function importVideo(event: FormEvent) {
    event.preventDefault();
    const validationError = validateVideoUrl(url);
    if (validationError) {
      setUrlError(validationError);
      setError(null);
      setMessage(null);
      setNextSteps([]);
      setHasQueuedJobs(false);
      return;
    }
    void submit(async () => {
      const result = provider === "default"
        ? await apiClient.importVideo(url.trim())
        : await apiClient.importVideo(url.trim(), provider);
      const available = result.availability === "available";
      setMessage(available
        ? `已导入《${result.title}》，下载任务已排队`
        : `已保存《${result.title}》的视频信息；当前状态为“${availabilityLabels[result.availability] ?? result.availability}”，未创建下载任务`);
      setNextSteps(available ? [
        "在任务中心查看下载、语音转写和观点分析的实际状态，三阶段会依次处理。",
        "全部处理完成后，返回“全部更新”打开内容，即可查看转写、观点和原文证据。",
      ] : [
        "打开原视频，确认链接有效且视频可以公开播放。",
        "视频恢复可用后，重新粘贴链接导入，再创建下载任务。",
      ]);
      setHasQueuedJobs(available);
      if (available) setUrl("");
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
      const importedResults = await apiClient.importWechat(batch);
      setResults(importedResults);
      const importedCount = importedResults.filter((result) => result.content).length;
      const failedCount = importedResults.length - importedCount;
      if (importedCount > 0) {
        setMessage(`已导入 ${importedCount} 篇文章${failedCount > 0 ? `，${failedCount} 篇失败` : ""}；成功内容的观点分析任务已排队`);
        setNextSteps(["在任务中心查看分析状态，完成后返回“全部更新”阅读文章与观点。"]);
        setHasQueuedJobs(true);
      }
    });
  }

  function importZhihuAnswers(event: FormEvent) {
    event.preventDefault();
    const validationError = validateZhihuBloggerName(zhihuName);
    if (validationError) {
      clearFeedback();
      setZhihuNameError(validationError);
      return;
    }
    void submit(async () => {
      const result = await apiClient.importZhihuAnswers(zhihuName.trim());
      setZhihuErrors(result.errors);
      if (result.items.length === 0) {
        setError(`未从知乎博主“${result.source.name}”入库任何回答${result.errors.length > 0 ? "，请查看失败原因" : ""}`);
        return false;
      }
      setMessage(`已从知乎博主“${result.source.name}”入库 ${result.items.length} 条回答${result.errors.length > 0 ? `，${result.errors.length} 条失败` : ""}；成功内容的观点分析任务已排队`);
      setNextSteps(["在任务中心查看观点分析的实际状态，完成后返回“全部更新”阅读回答与观点。"]);
      setHasQueuedJobs(true);
      setZhihuName("");
      return true;
    });
  }

  function importZhihuAnswer(event: FormEvent) {
    event.preventDefault();
    const validationError = validateZhihuAnswerUrl(zhihuUrl);
    if (validationError) {
      setUrlError(validationError);
      setError(null);
      setMessage(null);
      setNextSteps([]);
      setHasQueuedJobs(false);
      return;
    }
    void submit(async () => {
      const result = await apiClient.importZhihu(zhihuUrl.trim());
      setMessage(`已导入知乎回答《${result.title}》，观点分析任务已排队`);
      setNextSteps(["在任务中心查看观点分析的实际状态，完成后返回“全部更新”阅读回答与观点。"]);
      setHasQueuedJobs(true);
      setZhihuUrl("");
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
      setMessage(`已导入《${result.title}》，观点分析任务已排队；内容仅当前用户可见`);
      setNextSteps(["在任务中心查看分析状态，完成后返回“全部更新”阅读文章与观点。"]);
      setHasQueuedJobs(true);
    });
  }

  function selectZhihuMode(nextMode: ZhihuImportMode) {
    setZhihuMode(nextMode);
    clearFeedback();
  }

  function selectKind(nextKind: ImportKind) {
    setKind(nextKind);
    clearFeedback();
  }

  function navigateTabs(event: KeyboardEvent<HTMLButtonElement>, index: number) {
    let nextIndex: number | null = null;
    if (event.key === "ArrowRight") nextIndex = (index + 1) % importTabs.length;
    if (event.key === "ArrowLeft") nextIndex = (index - 1 + importTabs.length) % importTabs.length;
    if (event.key === "Home") nextIndex = 0;
    if (event.key === "End") nextIndex = importTabs.length - 1;
    if (nextIndex === null) return;
    event.preventDefault();
    const nextKind = importTabs[nextIndex][0];
    selectKind(nextKind);
    event.currentTarget.parentElement?.querySelectorAll<HTMLButtonElement>("[role='tab']")[nextIndex]?.focus();
  }

  return (
    <div className="dialog-backdrop">
      <section
        className="dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="import-dialog-title"
        ref={dialogRef}
        tabIndex={-1}
        onKeyDown={onKeyDown}
      >
        <div className="dialog-heading">
          <div><p className="eyebrow">添加到研究台</p><h2 id="import-dialog-title">导入内容</h2></div>
          <button type="button" className="text-button" onClick={onClose} aria-label="关闭导入">关闭</button>
        </div>
        <div className="import-tabs" role="tablist" aria-label="导入类型">
          {importTabs.map(([value, label], index) => (
            <button
              key={value}
              type="button"
              role="tab"
              id={`tab-${value}`}
              aria-selected={kind === value}
              aria-controls={`panel-${value}`}
              tabIndex={kind === value ? 0 : -1}
              onClick={() => selectKind(value)}
              onKeyDown={(event) => navigateTabs(event, index)}
            >{label}</button>
          ))}
        </div>
        <div role="tabpanel" id={`panel-${kind}`} aria-labelledby={`tab-${kind}`}>
          {kind === "video" && (
            <form className="import-form" onSubmit={importVideo} noValidate aria-busy={busy}>
              <label>
                视频链接
                <input
                  type="url"
                  value={url}
                  onChange={(event) => {
                    setUrl(event.target.value);
                    setUrlError(null);
                    setError(null);
                  }}
                  placeholder="https://www.bilibili.com/video/BV…"
                  required
                  inputMode="url"
                  autoComplete="url"
                  spellCheck={false}
                  data-autofocus
                  aria-invalid={Boolean(urlError)}
                  aria-describedby={`video-url-help${urlError ? " video-url-error" : ""}`}
                />
              </label>
              <p className="form-note" id="video-url-help">支持 YouTube 视频页、youtu.be 短链、B 站视频页和 b23.tv 短链。请粘贴完整链接，导入后可在任务中心查看下载与转写状态。</p>
              {urlError && <p className="field-error" id="video-url-error" role="alert">{urlError}</p>}
              <label>
                语音转写方式
                <select
                  value={provider}
                  onChange={(event) => setProvider(event.target.value as ASRSelection)}
                  disabled={busy}
                  aria-describedby={`asr-provider-help${effectiveProvider === "openai" ? " asr-provider-privacy" : ""}`}
                >
                  <option value="default">跟随默认</option>
                  <option value="local" disabled={Boolean(setup && !setup.asr.local.ready)}>
                    本地 FunASR{setup && !setup.asr.local.ready ? "（未就绪）" : ""}
                  </option>
                  <option value="openai" disabled={Boolean(setup && !setup.asr.openai.configured)}>
                    网络 ASR{setup && !setup.asr.openai.configured ? "（未就绪）" : ""}
                  </option>
                </select>
              </label>
              <p className={`form-note${selectedProviderReady ? "" : " field-error"}`} id="asr-provider-help">{providerHint}</p>
              {effectiveProvider === "openai" && (
                <p className="form-note provider-warning" id="asr-provider-privacy">
                  当前将使用网络 ASR：音频会发送到第三方服务。请仅处理有权分享的公开内容，并留意服务商的数据记录政策。
                </p>
              )}
              <button type="submit" className="primary-button" disabled={busy || !selectedProviderReady}>{busy ? "正在导入…" : "导入视频"}</button>
            </form>
          )}
          {kind === "wechat" && (
            <form className="import-form" onSubmit={importWechat} aria-busy={busy}>
              <label>文章链接，每行一个<textarea value={urls} onChange={(event) => setUrls(event.target.value)} rows={6} placeholder="https://mp.weixin.qq.com/s/…" required /></label>
              <p className="form-note">公开文章按链接去重。部分失败不会影响同一批次中的其他文章。</p>
              <button type="submit" className="primary-button" disabled={busy}>{busy ? "正在导入…" : "批量导入"}</button>
            </form>
          )}
          {kind === "zhihu" && (
            <form
              className="import-form"
              onSubmit={zhihuMode === "blogger" ? importZhihuAnswers : importZhihuAnswer}
              noValidate
              aria-busy={busy}
            >
              <div className="zhihu-mode-heading">
                <h3>{zhihuMode === "blogger" ? "按博主名字获取回答" : "按单条回答链接导入"}</h3>
                <button
                  type="button"
                  className="text-button"
                  disabled={busy}
                  onClick={() => selectZhihuMode(zhihuMode === "blogger" ? "answer" : "blogger")}
                >{zhihuMode === "blogger" ? "按回答链接导入" : "按博主名字导入"}</button>
              </div>
              {zhihuMode === "blogger" ? (
                <>
                  <label>
                    知乎博主名字
                    <input
                      value={zhihuName}
                      onChange={(event) => {
                        setZhihuName(event.target.value);
                        setZhihuNameError(null);
                        setError(null);
                      }}
                      placeholder="输入知乎上显示的博主名字"
                      required
                      maxLength={80}
                      autoComplete="off"
                      aria-invalid={Boolean(zhihuNameError)}
                      aria-describedby={`zhihu-name-help${zhihuNameError ? " zhihu-name-error" : ""}`}
                    />
                  </label>
                  <p className="form-note" id="zhihu-name-help">获取该博主最近20条回答。公开回答按文章处理，成功后可在任务中心查看观点分析状态。</p>
                  {zhihuNameError && <p className="field-error" id="zhihu-name-error" role="alert">{zhihuNameError}</p>}
                </>
              ) : (
                <>
                  <label>
                    知乎回答链接
                    <input
                      type="url"
                      value={zhihuUrl}
                      onChange={(event) => {
                        setZhihuUrl(event.target.value);
                        setUrlError(null);
                        setError(null);
                      }}
                      placeholder="https://www.zhihu.com/question/…/answer/…"
                      required
                      inputMode="url"
                      autoComplete="url"
                      spellCheck={false}
                      aria-invalid={Boolean(urlError)}
                      aria-describedby={`zhihu-url-help${urlError ? " zhihu-url-error" : ""}`}
                    />
                  </label>
                  <p className="form-note" id="zhihu-url-help">支持公开知乎回答页。导入后按文章生成观点分析，可在任务中心查看实际处理状态。</p>
                  {urlError && <p className="field-error" id="zhihu-url-error" role="alert">{urlError}</p>}
                </>
              )}
              <p className="form-note">匿名访问受限时，请在“设置 / 平台登录”登录一次。登录状态会保存在本机并自动复用，无需复制 Cookie。</p>
              <button type="submit" className="primary-button" disabled={busy}>
                {busy ? "正在导入…" : zhihuMode === "blogger" ? "获取最近 20 条回答" : "导入知乎回答"}
              </button>
            </form>
          )}
          {kind === "local" && (
            <form className="import-form" onSubmit={importLocal} aria-busy={busy}>
              <label>HTML 或文本文件<input type="file" accept=".html,.htm,.txt,text/html,text/plain" onChange={(event) => setFile(event.target.files?.[0] ?? null)} required /></label>
              <label>个人来源名称<input value={sourceName} onChange={(event) => setSourceName(event.target.value)} required /></label>
              <label>原文链接（可选）<input type="url" value={sourceUrl} onChange={(event) => setSourceUrl(event.target.value)} /></label>
              <label>发布时间（可选）<input type="datetime-local" value={publishedAt} onChange={(event) => setPublishedAt(event.target.value)} /></label>
              <p className="form-note">仅支持 UTF-8。文件为私有内容，只保存清理后的段落与纯文本，不执行 HTML。</p>
              <button type="submit" className="primary-button" disabled={busy}>{busy ? "正在导入…" : "导入本地文章"}</button>
            </form>
          )}
        </div>
        {message && (
          <div className="import-success">
            <p className="success-message" role="status">{message}</p>
            {nextSteps.length > 0 && (
              <div className="next-steps">
                <h3>接下来</h3>
                <ol>{nextSteps.map((step) => <li key={step}>{step}</li>)}</ol>
                {hasQueuedJobs && <button type="button" className="secondary-button" onClick={onShowJobs}>查看任务中心</button>}
              </div>
            )}
          </div>
        )}
        {error && <div className="error-message" role="alert">{error}</div>}
        {results.length > 0 && <ul className="import-results">{results.map((result) => (
          <li key={result.url}>
            <span className="import-url">{result.url}</span>
            {result.content
              ? <span>已导入《{result.content.title}》</span>
              : <><strong className="source-error">导入失败</strong><span className="source-error">{result.error}</span></>}
          </li>
        ))}</ul>}
        {zhihuErrors.length > 0 && (
          <section className="zhihu-import-failures" aria-label="知乎回答失败项">
            <h3>未入库的回答（{zhihuErrors.length}）</h3>
            <ul className="import-results">{zhihuErrors.map((failure) => (
              <li key={failure.url}>
                <span className="import-url">{failure.url}</span>
                <strong className="source-error">导入失败</strong>
                <span className="source-error">{failure.error}</span>
              </li>
            ))}</ul>
          </section>
        )}
      </section>
    </div>
  );
}
