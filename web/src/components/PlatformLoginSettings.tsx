import { useCallback, useEffect, useState } from "react";

import { apiClient } from "../api/client";
import type { BilibiliQRCode, BilibiliQRStatus, PlatformAuthStatus, PlatformName } from "../api/types";

export function PlatformLoginSettings() {
  const [platforms, setPlatforms] = useState<PlatformAuthStatus[]>([]);
  const [busy, setBusy] = useState<PlatformName | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [qr, setQr] = useState<BilibiliQRCode | null>(null);
  const [qrStatus, setQrStatus] = useState<BilibiliQRStatus["status"]>("pending");
  const [qrMessage, setQrMessage] = useState("请使用哔哩哔哩 App 扫码");
  const remoteBrowser = !["localhost", "127.0.0.1", "::1"].includes(window.location.hostname);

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

  useEffect(() => {
    if (!qr) return;
    let active = true;
    let timer: number | undefined;
    async function poll() {
      try {
        const result = await apiClient.pollBilibiliQRCode(qr!.id);
        if (!active) return;
        setQrStatus(result.status);
        setQrMessage(result.message);
        if (result.status === "connected") {
          setQr(null);
          await reload();
        } else if (result.status === "pending" || result.status === "scanned") {
          timer = window.setTimeout(poll, 2000);
        }
      } catch (reason) {
        if (active) setError(reason instanceof Error ? reason.message : "二维码状态读取失败");
      }
    }
    timer = window.setTimeout(poll, 0);
    return () => {
      active = false;
      if (timer !== undefined) window.clearTimeout(timer);
    };
  }, [qr, reload]);

  async function createQRCode() {
    setBusy("bilibili");
    setError(null);
    try {
      const created = await apiClient.createBilibiliQRCode();
      setQr(created);
      setQrStatus("pending");
      setQrMessage("请使用哔哩哔哩 App 扫码");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "二维码生成失败");
    } finally {
      setBusy(null);
    }
  }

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
      <p className="form-note">{remoteBrowser
        ? "B 站推荐直接扫码连接，无需操作服务器。YouTube 和知乎的登录窗口会在运行后端的电脑桌面打开。"
        : "点击“打开登录页”会弹出平台官方窗口。登录完成后回到这里点击“完成登录”，无需查找或复制 Cookie。"}</p>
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
                {platform.platform === "bilibili" && (
                  <button
                    type="button"
                    className="secondary-button"
                    disabled={busy !== null}
                    onClick={() => void createQRCode()}
                  >{busy === platform.platform ? "正在生成…" : "扫码连接"}</button>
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
      {qr && (
        <div className="qr-login-panel" role="status">
          <img src={qr.qr_code} alt="哔哩哔哩官方登录二维码" />
          <div>
            <strong>{qrMessage}</strong>
            <p className="form-note">使用哔哩哔哩 App 扫码，并在手机上确认登录。二维码 3 分钟内有效，确认后此页面自动完成连接。</p>
            {qrStatus === "expired" && <button type="button" className="secondary-button" onClick={() => void createQRCode()}>重新生成二维码</button>}
          </div>
        </div>
      )}
      <p className="form-note">“已保存”仅表示本机存在可复用 Cookie，不代表平台已验证其有效性；过期或被平台退出时需重新登录。</p>
    </section>
  );
}
