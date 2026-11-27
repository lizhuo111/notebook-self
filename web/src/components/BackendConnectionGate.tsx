import { useEffect, useState, type ReactNode } from "react";

import { ApiError, apiClient } from "../api/client";
import { appEvents } from "../api/events";
import { hasBackendConnection, isAndroidApp } from "../api/runtime";
import { BackendConnectionForm } from "./BackendConnectionForm";
import { Icon } from "./Icon";

export function BackendConnectionGate({ children }: { children: ReactNode }) {
  const native = isAndroidApp();
  const [connected, setConnected] = useState(() => native ? hasBackendConnection() : false);
  const [checking, setChecking] = useState(!native);
  const [authNotice, setAuthNotice] = useState<string | null>(null);

  useEffect(() => appEvents.on("unauthorized", ({ message }) => {
    setAuthNotice(message || "访问令牌已失效，请重新验证连接。");
    setConnected(false);
    setChecking(false);
  }), []);

  useEffect(() => {
    let active = true;
    if (native) {
      if (!hasBackendConnection()) return;
      apiClient.getHealth().catch((reason: unknown) => {
        if (active && reason instanceof ApiError && reason.status === 401) {
          setAuthNotice(reason.message || "访问令牌已失效，请重新验证连接。");
          setConnected(false);
        }
      });
      return () => { active = false; };
    }
    apiClient.getHealth()
      .then(() => { if (active) setConnected(true); })
      .catch((reason: unknown) => {
        if (active && !(reason instanceof ApiError && reason.status === 401)) setConnected(true);
      })
      .finally(() => { if (active) setChecking(false); });
    return () => { active = false; };
  }, [native]);

  if (checking) {
    return <main className="backend-gate"><p className="state-message" role="status">正在检查研究服务…</p></main>;
  }
  if (connected) return children;

  return (
    <main className="backend-gate">
      <section className="backend-gate-card" aria-labelledby="backend-gate-title">
        <span className="brand-mark"><Icon name="library" size={24} /></span>
        <p className="eyebrow">政经观点{native ? " · Android" : ""}</p>
        <h1 id="backend-gate-title">连接你的研究服务</h1>
        <p className="muted">在电脑或服务器上启动后端，然后输入地址和访问令牌。采集、转写和 AI 分析都在服务端完成。</p>
        {authNotice && <p className="field-error" role="alert">{authNotice}</p>}
        <BackendConnectionForm
          defaultBaseUrl={native ? undefined : window.location.origin}
          onConnected={() => {
            setAuthNotice(null);
            setConnected(true);
          }}
        />
      </section>
    </main>
  );
}
