import { useCallback, useEffect, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";

import { appEvents } from "../api/events";
import { useSources } from "../api/hooks";
import { apiUrl } from "../api/runtime";
import { BloggerTimeline } from "../components/BloggerTimeline";
import { ContentDetail } from "../components/ContentDetail";
import { ContentTimeline } from "../components/ContentTimeline";
import { DailyBrief } from "../components/DailyBrief";
import { HistoryRangeDialog } from "../components/HistoryRangeDialog";
import { ImportDialog } from "../components/ImportDialog";
import { Icon } from "../components/Icon";
import { JobCenter } from "../components/JobCenter";
import { ServiceStatus } from "../components/ServiceStatus";
import { SetupPanel } from "../components/SetupPanel";
import { SourceManager, type SourceManagerMode } from "../components/SourceManager";
import { SourceSidebar } from "../components/SourceSidebar";
import { TopicExplorer } from "../components/TopicExplorer";
import { useBrief } from "../hooks/useBrief";
import { useContents } from "../hooks/useContents";
import { useQueueSummary } from "../hooks/useQueueSummary";
import { workspacePath } from "../routes";

interface WorkspacePageProps {
  mode?: "topics" | "bloggers";
  pool?: boolean;
}

export function WorkspacePage(_props: WorkspacePageProps = {}) {
  const { sourceId, contentId } = useParams();
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const { sources, loading: sourcesLoading, error: sourcesError, reload, decrementUnread } = useSources();
  const [briefTimezone, setBriefTimezone] = useState("Asia/Shanghai");
  const today = new Date().toLocaleDateString("en-CA", { timeZone: briefTimezone });
  const briefState = useBrief(today);
  useEffect(() => {
    const serverTimezone = briefState.brief?.timezone;
    if (!serverTimezone || serverTimezone === briefTimezone) return;
    try {
      new Date().toLocaleDateString("en-CA", { timeZone: serverTimezone });
      setBriefTimezone(serverTimezone);
    } catch {
      // Ignore unrecognized timezone strings and keep the fallback.
    }
  }, [briefState.brief?.timezone, briefTimezone]);
  const contentState = useContents(sourceId);
  const queueState = useQueueSummary();
  const [navigationOpen, setNavigationOpen] = useState(false);
  const [detailOpen, setDetailOpen] = useState(false);
  const [detailExpanded, setDetailExpanded] = useState(false);
  const [managerMode, setManagerMode] = useState<SourceManagerMode | null>(null);
  const [importOpen, setImportOpen] = useState(false);
  const [setupOpen, setSetupOpen] = useState(false);
  const [jobsOpen, setJobsOpen] = useState(false);
  const [historyRangeOpen, setHistoryRangeOpen] = useState(false);
  const [timelineMode, setTimelineMode] = useState<"contents" | "topics">("contents");
  const selectedSource = sources.find((source) => source.source_id === sourceId);
  const selectedViewpointId = searchParams.get("viewpoint") ?? undefined;
  const onRead = useCallback((readContentId: string, readSourceId: string, readAt: string | null) => {
    contentState.markItemRead(readContentId, readAt);
    decrementUnread(readSourceId);
  }, [contentState.markItemRead, decrementUnread]);

  const onDeleted = useCallback((deletedContentId: string, deletedSourceId: string, wasUnread: boolean) => {
    contentState.removeItem(deletedContentId);
    if (wasUnread) decrementUnread(deletedSourceId);
    navigate(workspacePath(sourceId), { replace: true });
    setDetailOpen(false);
    setDetailExpanded(false);
  }, [contentState.removeItem, decrementUnread, navigate, sourceId]);

  useEffect(() => appEvents.on("jobs-settled", () => {
    reload();
    contentState.reload();
    briefState.sync();
  }), [reload, contentState.reload, briefState.sync]);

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
          <span className="brand-mark"><Icon name="library" size={22} /></span>
          <div className="brand-copy"><h1>政经观点</h1><p>让每一条观点，都有据可循</p></div>
        </div>
        <div className="header-actions">
          <ServiceStatus />
          <div className="header-navigation">
            <a className="text-button header-link" href={apiUrl("/docs")} target="_blank" rel="noreferrer noopener">API 文档<span className="sr-only">（在新窗口打开）</span></a>
            <button type="button" className="text-button" aria-label="设置 / 运行环境" onClick={() => setSetupOpen(true)}><Icon name="settings" /><span className="label-wide">设置</span><span className="label-compact">设置</span></button>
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
            >
              <Icon name="tasks" />
              <span>任务中心</span>
              {(queueState.summary?.active ?? 0) > 0 && (
                <span className="nav-queue-badge" aria-label={`当前 ${queueState.summary?.active} 项后台任务`}>
                  {queueState.summary?.active}
                </span>
              )}
            </button>
            <button
              type="button" className="text-button navigation-toggle"
              aria-expanded={navigationOpen} aria-controls="source-navigation"
              onClick={() => setNavigationOpen((value) => !value)}
            ><Icon name="users" /><span>我的关注</span></button>
            <button
              type="button" className="text-button detail-toggle"
              aria-expanded={detailOpen} aria-controls="content-detail"
              onClick={() => setDetailOpen((value) => !value)}
            ><Icon name="book" /><span>观点详情</span></button>
          </div>
          <div className="header-primary-actions">
            <button type="button" className="secondary-button add-source-button" onClick={() => setManagerMode("add")}><Icon name="folder" /><span>添加来源</span></button>
            <button type="button" className="primary-button import-button" onClick={() => setImportOpen(true)}><Icon name="import" /><span>导入内容</span></button>
          </div>
        </div>
      </header>
      <div className={`workspace-grid ${detailExpanded && contentId && !jobsOpen ? "detail-expanded" : ""}`}>
        <aside id="source-navigation" className={`source-pane ${navigationOpen ? "pane-open" : ""}`} aria-label="来源导航">
          <SourceSidebar
            sources={sources} selectedSourceId={sourceId} loading={sourcesLoading}
            error={sourcesError} onSelect={selectSource} onRetry={reload}
          />
          <button type="button" className="text-button manage-sources" onClick={() => setManagerMode("manage")}>管理来源与分组</button>
        </aside>
        <main className="timeline-pane">
          {sourceId && selectedSource ? (
            <BloggerTimeline
              {...contentState}
              source={selectedSource}
              selectedId={contentId}
              onSelect={selectContent}
              onOpenHistoryRange={() => setHistoryRangeOpen(true)}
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
              <div className="content-filter workspace-mode-switch" role="group" aria-label="研究视角切换">
                <span className="filter-label">视角</span>
                <div className="filter-options">
                  <button
                    type="button"
                    className="filter-button"
                    aria-pressed={timelineMode === "contents"}
                    onClick={() => setTimelineMode("contents")}
                  >内容时间线</button>
                  <button
                    type="button"
                    className="filter-button"
                    aria-pressed={timelineMode === "topics"}
                    onClick={() => setTimelineMode("topics")}
                  >观点主题</button>
                </div>
              </div>
              {timelineMode === "topics" ? (
                <TopicExplorer selectedViewpointId={selectedViewpointId} onSelect={selectContent} />
              ) : (
                <ContentTimeline {...contentState} selectedId={contentId} onSelect={selectContent} />
              )}
            </section>
          )}
        </main>
        <aside id="content-detail" className={`detail-pane ${detailOpen ? "pane-open" : ""}`} aria-label="观点详情">
          {jobsOpen ? <JobCenter onSelectContent={selectContent} /> : contentId ? (
            <ContentDetail
              contentId={contentId}
              selectedViewpointId={selectedViewpointId}
              expanded={detailExpanded}
              onToggleExpand={() => setDetailExpanded((value) => !value)}
              onRead={onRead}
              onDeleted={onDeleted}
              onContentLoaded={contentState.patchItem}
              onOpenJobs={() => setJobsOpen(true)}
            />
          ) : (
            <div className="detail-empty">
              <span className="detail-empty-icon"><Icon name="book" size={30} /></span>
              <p className="eyebrow">观点与证据</p>
              <h2>从一条内容开始</h2>
              <p>选择一条内容，即可查看 AI 归纳、出处与原文证据。</p>
              <span className="detail-empty-hint"><Icon name="sparkles" size={15} />每个观点都能回到原文</span>
            </div>
          )}
        </aside>
      </div>
      <footer className="app-footer">AI 归纳仅供研究，不代表事实结论或投资建议。</footer>
      {managerMode !== null && (
        <SourceManager
          sources={sources}
          initialMode={managerMode}
          onClose={() => setManagerMode(null)}
          onChanged={() => {
            reload();
            queueState.reload();
          }}
        />
      )}
      {setupOpen && <SetupPanel onClose={() => setSetupOpen(false)} />}
      {historyRangeOpen && selectedSource && (
        <HistoryRangeDialog
          source={selectedSource}
          onClose={() => setHistoryRangeOpen(false)}
          onShowJobs={showJobs}
          onQueued={() => {
            reload();
            contentState.reload();
            queueState.reload();
          }}
        />
      )}
      {importOpen && <ImportDialog
        onClose={() => setImportOpen(false)}
        onShowJobs={showJobs}
        onImported={() => {
          reload();
          contentState.reload();
          queueState.reload();
        }}
      />}
    </div>
  );
}
