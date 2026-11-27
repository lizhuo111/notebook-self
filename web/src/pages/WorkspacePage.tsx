import { useCallback, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";

import { useSources } from "../api/hooks";
import { BloggerTimeline } from "../components/BloggerTimeline";
import { ContentDetail } from "../components/ContentDetail";
import { ContentTimeline } from "../components/ContentTimeline";
import { DailyBrief } from "../components/DailyBrief";
import { ImportDialog } from "../components/ImportDialog";
import { JobCenter } from "../components/JobCenter";
import { ServiceStatus } from "../components/ServiceStatus";
import { SetupPanel } from "../components/SetupPanel";
import { SourceManager } from "../components/SourceManager";
import { SourceSidebar } from "../components/SourceSidebar";
import { useBrief } from "../hooks/useBrief";
import { useContents } from "../hooks/useContents";
import { workspacePath } from "../routes";

export function WorkspacePage() {
  const { sourceId, contentId } = useParams();
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const { sources, loading: sourcesLoading, error: sourcesError, reload } = useSources();
  const today = new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Shanghai" });
  const briefState = useBrief(today);
  const contentState = useContents(sourceId);
  const [navigationOpen, setNavigationOpen] = useState(false);
  const [detailOpen, setDetailOpen] = useState(false);
  const [managerOpen, setManagerOpen] = useState(false);
  const [importOpen, setImportOpen] = useState(false);
  const [setupOpen, setSetupOpen] = useState(false);
  const [jobsOpen, setJobsOpen] = useState(false);
  const selectedSource = sources.find((source) => source.source_id === sourceId);
  const selectedViewpointId = searchParams.get("viewpoint") ?? undefined;
  const onRead = useCallback(() => {
    reload();
    contentState.reload();
  }, [reload, contentState.reload]);

  function selectSource(nextSourceId?: string) {
    navigate(workspacePath(nextSourceId));
    setNavigationOpen(false);
  }

  function selectContent(nextContentId: string, viewpointId?: string) {
    navigate({
      pathname: workspacePath(sourceId, nextContentId),
      search: viewpointId ? `?viewpoint=${encodeURIComponent(viewpointId)}` : "",
    });
    setJobsOpen(false);
    setDetailOpen(true);
  }

  function showJobs() {
    setImportOpen(false);
    setJobsOpen(true);
    setDetailOpen(true);
  }

  return (
    <div className="app-shell">
      <header className="app-header">
        <div className="brand">
          <span className="brand-mark">研</span>
          <div><h1>政经观点</h1><p>个人研究台</p></div>
        </div>
        <div className="header-actions">
          <ServiceStatus />
          <a className="text-button" href="/docs" target="_blank" rel="noreferrer noopener">API 文档<span className="sr-only">（在新窗口打开）</span></a>
          <button type="button" className="text-button" onClick={() => setSetupOpen(true)}>设置 / 运行环境</button>
          <button type="button" className="text-button" onClick={() => setManagerOpen(true)}>添加来源</button>
          <button type="button" className="text-button" onClick={() => setImportOpen(true)}>导入内容</button>
          <button
            type="button"
            className="text-button"
            onClick={() => {
              const opening = !jobsOpen;
              setJobsOpen(opening);
              if (opening) setDetailOpen(true);
            }}
            aria-expanded={jobsOpen}
            aria-controls="content-detail"
          >任务中心</button>
          <button
            type="button" className="text-button navigation-toggle"
            aria-expanded={navigationOpen} aria-controls="source-navigation"
            onClick={() => setNavigationOpen((value) => !value)}
          >我的关注</button>
          <button
            type="button" className="text-button detail-toggle"
            aria-expanded={detailOpen} aria-controls="content-detail"
            onClick={() => setDetailOpen((value) => !value)}
          >观点详情</button>
        </div>
      </header>
      <div className="workspace-grid">
        <aside id="source-navigation" className={`source-pane ${navigationOpen ? "pane-open" : ""}`} aria-label="来源导航">
          <SourceSidebar
            sources={sources} selectedSourceId={sourceId} loading={sourcesLoading}
            error={sourcesError} onSelect={selectSource} onRetry={reload}
          />
          <button type="button" className="text-button manage-sources" onClick={() => setManagerOpen(true)}>管理来源与分组</button>
        </aside>
        <main className="timeline-pane">
          {sourceId && selectedSource ? (
            <BloggerTimeline
              {...contentState} source={selectedSource} selectedId={contentId} onSelect={selectContent}
            />
          ) : sourceId ? (
            <section data-testid="blogger-timeline" aria-label="博主历史">
              <p className="state-message" role="status">{sourcesLoading ? "正在加载博主…" : "该来源不在当前用户的订阅中"}</p>
            </section>
          ) : (
            <section data-testid="all-updates" aria-label="全部更新">
              <DailyBrief
                {...briefState} onRefresh={briefState.refresh} onSelect={selectContent}
                sourceNames={Object.fromEntries(contentState.items.map((item) => [item.id, item.source_name]))}
              />
              <ContentTimeline {...contentState} selectedId={contentId} onSelect={selectContent} />
            </section>
          )}
        </main>
        <aside id="content-detail" className={`detail-pane ${detailOpen ? "pane-open" : ""}`} aria-label="观点详情">
          {jobsOpen ? <JobCenter /> : contentId ? (
            <ContentDetail
              contentId={contentId}
              selectedViewpointId={selectedViewpointId}
              onRead={onRead}
              onJobCreated={() => setJobsOpen(true)}
            />
          ) : (
            <><p className="eyebrow">观点与证据</p><h2>选择一条内容</h2><p className="state-message">查看 AI 归纳、原始出处和可定位的原文证据。</p></>
          )}
        </aside>
      </div>
      <footer className="app-footer">AI 归纳仅供研究，不代表事实结论或投资建议。</footer>
      {managerOpen && <SourceManager sources={sources} onClose={() => setManagerOpen(false)} onChanged={reload} />}
      {setupOpen && <SetupPanel onClose={() => setSetupOpen(false)} />}
      {importOpen && <ImportDialog
        onClose={() => setImportOpen(false)}
        onShowJobs={showJobs}
        onImported={() => {
          reload();
          contentState.reload();
        }}
      />}
    </div>
  );
}
