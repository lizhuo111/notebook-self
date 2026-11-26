import { useState } from "react";
import { useNavigate, useParams } from "react-router-dom";

import { useSources } from "../api/hooks";
import { SourceSidebar } from "../components/SourceSidebar";
import { workspacePath } from "../routes";

export function WorkspacePage() {
  const { sourceId, contentId } = useParams();
  const navigate = useNavigate();
  const { sources, loading, error, reload } = useSources();
  const [navigationOpen, setNavigationOpen] = useState(false);
  const [detailOpen, setDetailOpen] = useState(false);
  const selectedSource = sources.find((source) => source.source_id === sourceId);

  function selectSource(nextSourceId?: string) {
    navigate(workspacePath(nextSourceId));
    setNavigationOpen(false);
  }

  return (
    <div className="app-shell">
      <header className="app-header">
        <div className="brand">
          <span className="brand-mark">研</span>
          <div><h1>政经观点</h1><p>个人研究台</p></div>
        </div>
        <div className="header-actions">
          <button type="button" className="text-button">添加来源</button>
          <button type="button" className="text-button">同步状态</button>
          <button
            type="button"
            className="text-button navigation-toggle"
            aria-expanded={navigationOpen}
            aria-controls="source-navigation"
            onClick={() => setNavigationOpen((value) => !value)}
          >我的关注</button>
          <button
            type="button"
            className="text-button detail-toggle"
            aria-expanded={detailOpen}
            aria-controls="content-detail"
            onClick={() => setDetailOpen((value) => !value)}
          >观点详情</button>
        </div>
      </header>
      <div className="workspace-grid">
        <aside
          id="source-navigation"
          className={`source-pane ${navigationOpen ? "pane-open" : ""}`}
          aria-label="来源导航"
        >
          <SourceSidebar
            sources={sources}
            selectedSourceId={sourceId}
            loading={loading}
            error={error}
            onSelect={selectSource}
            onRetry={reload}
          />
        </aside>
        <main className="timeline-pane">
          {sourceId ? (
            <section data-testid="blogger-timeline" aria-label="博主历史">
              <div className="pane-heading">
                <div><p className="eyebrow">博主历史</p><h2>{selectedSource?.alias || selectedSource?.name || "正在加载博主…"}</h2></div>
              </div>
              <p className="state-message">暂无内容，完成同步后将在这里按时间展示观点。</p>
            </section>
          ) : (
            <section data-testid="all-updates" aria-label="全部更新">
              <div className="brief-placeholder">
                <p className="eyebrow">今日简报</p>
                <p className="muted">简报与有来源的重点将在这里展示。</p>
              </div>
              <div className="pane-heading"><h2>内容时间线</h2><span className="muted">最新优先</span></div>
              <p className="state-message">暂无内容，添加来源或导入一篇文章开始研究。</p>
            </section>
          )}
        </main>
        <aside
          id="content-detail"
          className={`detail-pane ${detailOpen ? "pane-open" : ""}`}
          aria-label="观点详情"
        >
          <p className="eyebrow">观点与证据</p>
          <h2>{contentId ? "正在加载内容…" : "选择一条内容"}</h2>
          <p className="state-message">
            {contentId ? "内容详情将在加载后显示。" : "查看 AI 归纳、原始出处和可定位的原文证据。"}
          </p>
        </aside>
      </div>
      <footer className="app-footer">AI 归纳仅供研究，不代表事实结论或投资建议。</footer>
    </div>
  );
}
