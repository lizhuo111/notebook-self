import { useState, type FormEvent } from "react";

import { apiClient } from "../../api/client";
import type { ASRProvider } from "../../api/types";
import { useSetupStatus } from "../../hooks/useSetupStatus";
import { validateVideoUrl } from "../../utils/videoUrl";
import type { ImportRequestState } from "./useImportRequest";

type ASRSelection = "default" | ASRProvider;

const providerLabels: Record<ASRProvider, string> = {
  local: "本地 FunASR",
  openai: "网络 ASR",
};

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

interface VideoImportFormProps {
  request: ImportRequestState;
}

export function VideoImportForm({ request }: VideoImportFormProps) {
  const [provider, setProvider] = useState<ASRSelection>("default");
  const [url, setUrl] = useState("");
  const [urlError, setUrlError] = useState<string | null>(null);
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

  function importVideo(event: FormEvent) {
    event.preventDefault();
    const validationError = validateVideoUrl(url);
    if (validationError) {
      setUrlError(validationError);
      request.setError(null);
      request.setMessage(null);
      request.setNextSteps([]);
      request.setHasQueuedJobs(false);
      return;
    }
    void request.submit(async () => {
      const result = provider === "default"
        ? await apiClient.importVideo(url.trim())
        : await apiClient.importVideo(url.trim(), provider);
      const available = result.availability === "available";
      request.setMessage(available
        ? `已导入《${result.title}》，下载任务已排队`
        : `已保存《${result.title}》的视频信息；当前状态为“${availabilityLabels[result.availability] ?? result.availability}”，未创建下载任务`);
      request.setNextSteps(available ? [
        "在任务中心查看下载、语音转写和观点分析的实际状态，三阶段会依次处理。",
        "全部处理完成后，返回“全部更新”打开内容，即可查看转写、观点和原文证据。",
      ] : [
        "打开原视频，确认链接有效且视频可以公开播放。",
        "视频恢复可用后，重新粘贴链接导入，再创建下载任务。",
      ]);
      request.setHasQueuedJobs(available);
      if (available) setUrl("");
    });
  }

  return (
    <form className="import-form" onSubmit={importVideo} noValidate aria-busy={request.busy}>
      <label>
        视频链接
        <input
          type="url"
          value={url}
          onChange={(event) => {
            setUrl(event.target.value);
            setUrlError(null);
            request.setError(null);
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
          disabled={request.busy}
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
      <button type="submit" className="primary-button" disabled={request.busy || !selectedProviderReady}>{request.busy ? "正在导入…" : "导入视频"}</button>
    </form>
  );
}
