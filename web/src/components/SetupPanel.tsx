import type {
  RemoteSettingsStatus,
  SetupComponentStatus as SetupComponent,
  SetupStatus,
} from "../api/types";
import { useDialogAccessibility } from "../hooks/useDialogAccessibility";
import { useSetupStatus } from "../hooks/useSetupStatus";
import { PlatformLoginSettings } from "./PlatformLoginSettings";

interface SetupPanelProps {
  onClose: () => void;
}

function providerLabel(provider: string) {
  if (provider === "local") return "本地 FunASR";
  if (provider === "openai") return "网络 ASR";
  return `未知 Provider（${provider || "未配置"}）`;
}

function authenticationLabel(remote: RemoteSettingsStatus) {
  const anonymous = remote.anonymous ?? remote.anonymous_allowed ?? false;
  if (remote.credential_configured) {
    return anonymous ? "API 密钥（已配置），也允许匿名访问" : "API 密钥（已配置）";
  }
  return anonymous ? "匿名访问（无需 API 密钥）" : "API 密钥（未配置）";
}

function formatBytes(bytes: number) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  if (bytes < 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  return `${(bytes / (1024 * 1024 * 1024)).toFixed(1)} GB`;
}

function ComponentRow({ component }: { component: SetupComponent }) {
  return (
    <li className="setup-component">
      <div className="setup-component-heading">
        <strong>{component.label}</strong>
        <span className={component.available ? "setup-ready" : "setup-attention"}>
          {component.available ? "文件已找到" : "未就绪"}
        </span>
      </div>
      {component.path && <code className="setup-path">{component.path}</code>}
      <p>{component.detail}{component.size_bytes !== null ? `；大小 ${formatBytes(component.size_bytes)}` : ""}</p>
    </li>
  );
}

function RemoteSection({ title, headingId, remote }: {
  title: string;
  headingId: string;
  remote: RemoteSettingsStatus;
}) {
  return (
    <section className="setup-section" aria-labelledby={headingId}>
      <div className="setup-section-heading">
        <h3 id={headingId}>{title}</h3>
        <span className={remote.configured ? "setup-ready" : "setup-attention"}>
          {remote.configured ? "配置完整" : "需要配置"}
        </span>
      </div>
      <dl className="setup-details">
        <div><dt>模型</dt><dd><code>{remote.model || "未配置"}</code></dd></div>
        <div><dt>服务地址（已脱敏）</dt><dd><code className="setup-path">{remote.base_url ?? "地址无效或未配置"}</code></dd></div>
        <div><dt>认证方式</dt><dd>{authenticationLabel(remote)}</dd></div>
        <div><dt>连接测试</dt><dd>未执行，此面板仅读取配置</dd></div>
      </dl>
    </section>
  );
}

function SetupDetails({ setup }: { setup: SetupStatus }) {
  const local = setup.asr.local;
  const converter = local.audio_converter;
  const localComponents = [local.runtime, ...local.models, converter.script, converter.powershell, converter.ffmpeg];

  return (
    <div className="setup-content">
      <section className="setup-section setup-overview" aria-labelledby="setup-overview-heading">
        <div className="setup-section-heading">
          <h3 id="setup-overview-heading">配置概览</h3>
          <span className={setup.status === "ready" ? "setup-ready" : "setup-attention"}>
            {setup.status === "ready" ? "本地文件与配置已就绪" : "需要处理"}
          </span>
        </div>
        <dl className="setup-details">
          <div>
            <dt>默认 ASR Provider</dt>
            <dd>{providerLabel(setup.asr.default_provider)}（{setup.asr.default_provider_ready ? "配置已就绪" : "未就绪"}）</dd>
          </div>
          <div><dt>服务访问范围</dt><dd>{setup.configuration.loopback_only ? "仅本机回环地址" : "不限于本机回环地址，请检查监听配置"}</dd></div>
        </dl>
      </section>

      <PlatformLoginSettings />

      <section className="setup-section" aria-labelledby="setup-local-heading">
        <div className="setup-section-heading">
          <h3 id="setup-local-heading">本地 FunASR</h3>
          <span className={local.ready ? "setup-ready" : "setup-attention"}>{local.ready ? "文件已就绪" : "未就绪"}</span>
        </div>
        <p className="setup-root">模型与运行环境目录：<code className="setup-path">{local.root}</code></p>
        <p className={converter.ready ? "setup-ready" : "setup-attention"}>
          音频转换器：{converter.ready ? "所需文件已找到" : "未就绪"}
        </p>
        <ul className="setup-components">
          {localComponents.map((component) => <ComponentRow key={component.id} component={component} />)}
        </ul>
      </section>

      <RemoteSection title="网络 ASR" headingId="setup-remote-asr-heading" remote={setup.asr.openai} />
      <RemoteSection title="LLM 观点分析" headingId="setup-llm-heading" remote={setup.llm} />

      <section className="setup-section" aria-labelledby="setup-recommendations-heading">
        <h3 id="setup-recommendations-heading">配置建议</h3>
        {setup.recommendations.length > 0 ? (
          <ul className="setup-recommendations">
            {setup.recommendations.map((recommendation) => (
              <li key={`${recommendation.code}-${recommendation.setting ?? ""}`}>
                <div className="setup-recommendation-meta">
                  <code>{recommendation.code}</code>
                  {recommendation.setting && <code>{recommendation.setting}</code>}
                </div>
                <p>{recommendation.message}</p>
              </li>
            ))}
          </ul>
        ) : <p className="muted">暂无配置建议。这不代表已运行模型或测试第三方连接。</p>}
      </section>

      <div className="setup-restart-note">
        <strong>修改配置后需重启</strong>
        <p>
          API 与模型配置只读，不提供在线保存或连接测试。请手动编辑项目根目录的 <code>{setup.configuration.env_file}</code>；
          {setup.configuration.restart_required_for_env_changes ? "保存后重启后端服务与后台工作进程，再重新读取。" : "保存后按项目要求重新加载配置。"}
          此处不会读取或显示密钥。
        </p>
      </div>
    </div>
  );
}

export function SetupPanel({ onClose }: SetupPanelProps) {
  const { setup, loading, error, reload } = useSetupStatus();
  const { dialogRef, onKeyDown } = useDialogAccessibility(onClose);

  return (
    <div className="dialog-backdrop">
      <section
        className="dialog setup-panel"
        role="dialog"
        aria-modal="true"
        aria-labelledby="setup-panel-title"
        ref={dialogRef}
        tabIndex={-1}
        onKeyDown={onKeyDown}
      >
        <div className="dialog-heading">
          <div><p className="eyebrow">设置</p><h2 id="setup-panel-title">运行环境</h2></div>
          <button type="button" className="text-button" onClick={onClose} aria-label="关闭运行环境">关闭</button>
        </div>
        <div className="setup-toolbar">
          <p className="form-note">仅检查本机文件与环境配置，不运行 ASR、音频转换器或第三方连接测试。</p>
          <button type="button" className="secondary-button" onClick={reload} disabled={loading}>
            {loading ? "正在读取…" : "重新读取配置"}
          </button>
        </div>
        {loading && !setup && <p className="state-message" role="status">正在读取运行环境…</p>}
        {error && (
          <div className="error-message" role="alert">
            <p>{error}</p>
            {setup && <p>当前显示上次成功读取的结果，请重新读取以更新。</p>}
          </div>
        )}
        {setup && <SetupDetails setup={setup} />}
      </section>
    </div>
  );
}
