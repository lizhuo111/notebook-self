import { useState, type FormEvent } from "react";

import { apiClient } from "../api/client";
import { getBackendConnection, saveBackendConnection, validateBackendConnection } from "../api/runtime";

export function BackendConnectionForm({ onConnected, defaultBaseUrl }: { onConnected?: () => void; defaultBaseUrl?: string }) {
  const initial = getBackendConnection();
  const [baseUrl, setBaseUrl] = useState(initial.baseUrl || defaultBaseUrl || "");
  const [accessToken, setAccessToken] = useState(initial.accessToken);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState(false);

  async function connect(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    setSuccess(false);
    try {
      const candidate = validateBackendConnection({ baseUrl, accessToken });
      const health = await apiClient.getHealth(candidate);
      if (health.status !== "ok") throw new Error("服务健康检查未通过");
      saveBackendConnection(candidate);
      setSuccess(true);
      onConnected?.();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "无法连接后端服务");
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="backend-connection-form" onSubmit={connect} aria-busy={busy}>
      <label>
        后端服务地址
        <input
          type="url"
          value={baseUrl}
          onChange={(event) => { setBaseUrl(event.target.value); setError(null); setSuccess(false); }}
          placeholder="http://192.168.1.10:8765"
          inputMode="url"
          autoComplete="url"
          spellCheck={false}
          required
        />
      </label>
      <p className="form-note">填写运行 `start.ps1` 的电脑在当前网络中的地址，不要填写手机自身的 `127.0.0.1`。</p>
      <label>
        访问令牌
        <input
          type="password"
          value={accessToken}
          onChange={(event) => { setAccessToken(event.target.value); setError(null); setSuccess(false); }}
          placeholder="由后端移动访问配置生成"
          autoComplete="off"
          required
        />
      </label>
      <p className="form-note">令牌只保存在当前应用中，请求时通过专用请求头发送，不会出现在链接里。</p>
      {error && <p className="field-error" role="alert">{error}</p>}
      {success && <p className="success-message" role="status">后端连接成功，可以继续使用研究台。</p>}
      <button type="submit" className="primary-button" disabled={busy}>{busy ? "正在测试连接…" : "保存并测试连接"}</button>
    </form>
  );
}
