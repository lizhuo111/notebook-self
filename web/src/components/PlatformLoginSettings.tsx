import { useCallback, useEffect, useState } from "react";

import { apiClient } from "../api/client";
import type { PlatformAuthStatus, PlatformName } from "../api/types";

export function PlatformLoginSettings() {
  const [platforms, setPlatforms] = useState<PlatformAuthStatus[]>([]);
  const [busy, setBusy] = useState<PlatformName | null>(null);
  const [error, setError] = useState<string | null>(null);

  const reload = useCallback(async () => {
    try {
      const result: unknown = await apiClient.listPlatformAuth();
      if (!Array.isArray(result)) throw new Error("平台登录状态响应格式无效");
      setPlatforms(result);
      setError(null);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "无法读取平台登录状态");
    }
  }, []);

  useEffect(() => {
    void reload();
  }, [reload]);

  async function update(platform: PlatformName, action: () => Promise<PlatformAuthStatus>) {
    setBusy(platform);
    setError(null);
    try {
      const updated = await action();
      setPlatforms((current) => current.map((item) => item.platform === platform ? updated : item));
    } catch (reason) {
      const message = reason instanceof Error ? reason.message : "平台登录操作失败";
      await reload();
      setError(message);
    } finally {
      setBusy(null);
    }
  }

  return (
    <section className="setup-section" aria-labelledby="platform-login-heading">
      <div className="setup-section-heading">
        <div>
          <h3 id="platform-login-heading">平台登录</h3>
          <p className="form-note">仅在公开内容访问受限时登录。每个平台只需登录一次，后续采集自动复用本机会话。</p>
        </div>
        <button type="button" className="text-button" onClick={() => void reload()}>刷新状态</button>
      </div>
      <p className="form-note">点击“打开登录页”会弹出平台官方窗口。登录完成后回到这里点击“完成登录”，无需查找或复制 Cookie。</p>
      {error && <p className="field-error" role="alert">{error}</p>}
      <div className="platform-login-list">
        {platforms.map((platform) => {
          const loginOpen = ["opening", "waiting_for_login", "saving"].includes(platform.state);
          return (
            <article className="platform-login-item" key={platform.platform} role="region" aria-label={`${platform.label}登录`}>
              <div>
                <strong>{platform.label}</strong>
                <span className={platform.session_saved ? "setup-ready" : "muted"}>
                  {platform.session_saved ? `已保存 ${platform.cookie_count} 项会话，可自动复用` : "尚未保存登录状态"}
                </span>
              </div>
              <div className="platform-login-actions">
                {loginOpen ? (
                  <button
                    type="button"
                    className="primary-button"
                    disabled={busy !== null}
                    onClick={() => void update(platform.platform, () => apiClient.finishPlatformLogin(platform.platform))}
                  >{busy === platform.platform ? "正在保存…" : "完成登录"}</button>
                ) : (
                  <button
                    type="button"
                    className="secondary-button"
                    disabled={busy !== null}
                    onClick={() => void update(platform.platform, () => apiClient.startPlatformLogin(platform.platform))}
                  >{busy === platform.platform ? "正在打开…" : platform.session_saved ? "重新登录" : "打开登录页"}</button>
                )}
                {platform.session_saved && !loginOpen && (
                  <button
                    type="button"
                    className="text-button"
                    disabled={busy !== null}
                    onClick={() => void update(platform.platform, () => apiClient.clearPlatformSession(platform.platform))}
                  >清除本机登录</button>
                )}
              </div>
              {platform.error && <p className="field-error">{platform.error}</p>}
            </article>
          );
        })}
      </div>
      <p className="form-note">“已保存”仅表示本机存在可复用 Cookie，不代表平台已验证其有效性；过期或被平台退出时需重新登录。</p>
    </section>
  );
}
