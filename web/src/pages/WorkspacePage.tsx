import { useCallback, useEffect, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";

import { apiClient } from "../api/client";
import { appEvents } from "../api/events";
import { useSources } from "../api/hooks";
import type { Content, PoolVideoItem, ResearchTopic, Viewpoint } from "../api/types";
import { BloggerPoolView } from "../components/BloggerPoolView";
import { ContentDetail } from "../components/ContentDetail";
import { HistoryRangeDialog } from "../components/HistoryRangeDialog";
import { Icon } from "../components/Icon";
import { ImportDialog } from "../components/ImportDialog";
import { JobCenter } from "../components/JobCenter";
import { ResearchTopicRail } from "../components/ResearchTopicRail";
import { ServiceStatus } from "../components/ServiceStatus";
import { SetupPanel } from "../components/SetupPanel";
import { SourceManager } from "../components/SourceManager";
import { SourceSidebar } from "../components/SourceSidebar";
import { AssignTopicDialog, CreateEditTopicDialog } from "../components/TopicDialogs";
import { TopicTimelineView } from "../components/TopicTimelineView";
import { ViewpointPoolView } from "../components/ViewpointPoolView";
import { useContents } from "../hooks/useContents";
import { useQueueSummary } from "../hooks/useQueueSummary";
import { useResearchTopics } from "../hooks/useResearchTopics";
import { bloggersPath, topicsPath } from "../routes";

interface WorkspacePageProps {
  mode?: "topics" | "bloggers";
  pool?: boolean;
}

type TopicDialogState =
  | null
  | { kind: "create"; seedContentId?: string; seedViewpointId?: string; initialName?: string }
  | { kind: "edit"; topic: ResearchTopic };

type AssignDialogState =
  | null
  | { mode: "content"; targetId: string; targetTitle: string; selectedTopicIds: string[] }
  | { mode: "viewpoint"; targetId: string; targetTitle: string; selectedTopicIds: string[] };

export function WorkspacePage({ mode = "topics", pool = false }: WorkspacePageProps) {
  const { topicId: routeTopicId, sourceId: routeSourceId } = useParams();
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();

  const { sources, loading: sourcesLoading, error: sourcesError, reload: reloadSources, decrementUnread } = useSources();
  const { topics, loading: topicsLoading, error: topicsError, reload: reloadTopics } = useResearchTopics();
  const queueState = useQueueSummary();

  const effectiveSourceId = mode === "bloggers"
    ? (routeSourceId ?? sources[0]?.source_id)
    : undefined;
  const contentState = useContents(effectiveSourceId);

  const activeTopicId = pool
    ? "pool"
    : routeTopicId ?? topics[0]?.id ?? "pool";
  const activeTopic = activeTopicId !== "pool" ? topics.find((t) => t.id === activeTopicId) : undefined;
  const selectedSource = effectiveSourceId
    ? sources.find((s) => s.source_id === effectiveSourceId)
    : undefined;

  const contentId = searchParams.get("content") ?? undefined;
  const selectedViewpointId = searchParams.get("viewpoint") ?? undefined;

  const [navigationOpen, setNavigationOpen] = useState(false);
  const [detailOpen, setDetailOpen] = useState(false);
  const [detailExpanded, setDetailExpanded] = useState(false);
  const [managerOpen, setManagerOpen] = useState(false);
  const [importOpen, setImportOpen] = useState(false);
  const [setupOpen, setSetupOpen] = useState(false);
  const [jobsOpen, setJobsOpen] = useState(false);
  const [historyRangeOpen, setHistoryRangeOpen] = useState(false);
  const [topicDialog, setTopicDialog] = useState<TopicDialogState>(null);
  const [assignDialog, setAssignDialog] = useState<AssignDialogState>(null);
  const [syncingSource, setSyncingSource] = useState(false);
  const [poolCounts, setPoolCounts] = useState<{ total: number | null; unassigned: number | null }>({
    total: null,
    unassigned: null,
  });
  const [dataRevision, setDataRevision] = useState(0);

  const bumpData = useCallback(() => {
    setDataRevision((v) => v + 1);
    reloadTopics();
  }, [reloadTopics]);

  const handlePoolCounts = useCallback((total: number, unassigned: number) => {
    setPoolCounts({ total, unassigned });
  }, []);

  useEffect(() => {
    let active = true;
    apiClient.listPoolVideos({ limit: 1 })
      .then((res) => {
        if (active) setPoolCounts({ total: res.total_count, unassigned: res.unassigned_count });
      })
      .catch(() => {
        // Ignore transient pool count errors; main view surfaces errors directly.
      });
    return () => { active = false; };
  }, [dataRevision]);

  const onRead = useCallback((readContentId: string, readSourceId: string, readAt: string | null) => {
    contentState.markItemRead(readContentId, readAt);
    decrementUnread(readSourceId);
  }, [contentState.markItemRead, decrementUnread]);

  const onDeleted = useCallback((deletedContentId: string, deletedSourceId: string, wasUnread: boolean) => {
    contentState.removeItem(deletedContentId);
    if (wasUnread) decrementUnread(deletedSourceId);
    if (mode === "bloggers") {
      navigate(bloggersPath(effectiveSourceId), { replace: true });
    } else {
      navigate(topicsPath(activeTopicId), { replace: true });
    }
    setDetailOpen(false);
    setDetailExpanded(false);
    bumpData();
  }, [contentState.removeItem, decrementUnread, navigate, mode, effectiveSourceId, activeTopicId, bumpData]);

  useEffect(() => appEvents.on("jobs-settled", () => {
    reloadSources();
    reloadTopics();
    contentState.reload();
    setDataRevision((v) => v + 1);
  }), [reloadSources, reloadTopics, contentState.reload]);

  function selectTopic(nextTopicId: string) {
    navigate(topicsPath(nextTopicId));
    setNavigationOpen(false);
  }

  function selectSource(nextSourceId?: string) {
    navigate(bloggersPath(nextSourceId));
    setNavigationOpen(false);
  }

  function selectContent(nextContentId: string, viewpointId?: string) {
    if (mode === "bloggers") {
      navigate(bloggersPath(effectiveSourceId, nextContentId, viewpointId));
    } else {
      navigate(topicsPath(activeTopicId, nextContentId, viewpointId));
    }
    setJobsOpen(false);
    setDetailOpen(true);
  }

  function showJobs() {
    setImportOpen(false);
    setJobsOpen(true);
    setDetailOpen(true);
  }

  async function handleDeleteTopic(topic: ResearchTopic) {
    try {
      await apiClient.deleteResearchTopic(topic.id);
      if (activeTopicId === topic.id) {
        navigate(topicsPath("pool"), { replace: true });
      }
      bumpData();
    } catch {
      // Reload to reflect latest server state.
      reloadTopics();
    }
  }

  async function handleSyncSource() {
    if (!selectedSource?.subscription_id) return;
    setSyncingSource(true);
    try {
      await apiClient.syncSubscription(selectedSource.subscription_id);
      queueState.reload();
    } finally {
      setSyncingSource(false);
    }
  }

  function openAssignForPoolItem(item: PoolVideoItem) {
    setAssignDialog({
      mode: "content",
      targetId: item.content_id,
      targetTitle: item.title,
      selectedTopicIds: item.topics.map((t) => t.id),
    });
  }

  function openAssignForContent(item: Content) {
    setAssignDialog({
      mode: "content",
      targetId: item.id,
      targetTitle: item.title,
      selectedTopicIds: item.topic_ids ?? [],
    });
  }

  function openAssignForViewpoint(vp: Viewpoint) {
    setAssignDialog({
      mode: "viewpoint",
      targetId: vp.id,
      targetTitle: vp.topic_label,
      selectedTopicIds: vp.topic_ids ?? [],
    });
  }

  return (
    <div className="app-shell">
      <header className="app-header">
        <div className="header-brand-group">
          <div className="brand">
            <span className="brand-mark"><Icon name="library" size={22} /></span>
            <div className="brand-copy"><h1>政经观点</h1><p>让每一条观点，都有据可循</p></div>
          </div>
          <nav className="workspace-mode-tabs" aria-label="主工作区切换">
            <button
              type="button"
              className={`workspace-mode-tab ${mode === "topics" ? "active" : ""}`}
              aria-current={mode === "topics" ? "page" : undefined}
              onClick={() => navigate(topicsPath(routeTopicId ?? topics[0]?.id ?? "pool"))}
            >
              <span>议题研究</span>
              <span className="mode-tab-count">{topics.length}</span>
            </button>
            <button
              type="button"
              className={`workspace-mode-tab ${mode === "bloggers" ? "active" : ""}`}
              aria-current={mode === "bloggers" ? "page" : undefined}
              onClick={() => navigate(bloggersPath(sources[0]?.source_id))}
            >
              <span>博主池</span>
              <span className="mode-tab-count">{sources.length}</span>
            </button>
          </nav>
        </div>

        <div className="header-actions">
          <ServiceStatus />
          <div className="header-navigation">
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
            <button type="button" className="text-button" aria-label="设置 / 运行环境" onClick={() => setSetupOpen(true)}>
              <Icon name="settings" />
              <span className="label-wide">设置</span>
              <span className="label-compact">设置</span>
            </button>
            <button
              type="button" className="text-button navigation-toggle"
              aria-expanded={navigationOpen} aria-controls="source-navigation"
              onClick={() => setNavigationOpen((value) => !value)}
            >
              <Icon name="users" />
              <span>{mode === "topics" ? "研究议题" : "博主池"}</span>
            </button>
            <button
              type="button" className="text-button detail-toggle"
              aria-expanded={detailOpen} aria-controls="content-detail"
              onClick={() => setDetailOpen((value) => !value)}
            >
              <Icon name="book" />
              <span>观点详情</span>
            </button>
          </div>
          <div className="header-primary-actions">
            <button type="button" className="primary-button import-button" onClick={() => setImportOpen(true)}>
              <Icon name="import" />
              <span>导入内容</span>
            </button>
          </div>
        </div>
      </header>

      <div className={`workspace-grid ${detailExpanded && contentId && !jobsOpen ? "detail-expanded" : ""}`}>
        <aside id="source-navigation" className={`source-pane ${navigationOpen ? "pane-open" : ""}`} aria-label={mode === "topics" ? "研究议题导航" : "博主导航"}>
          {mode === "topics" ? (
            <ResearchTopicRail
              topics={topics}
              activeTopicId={activeTopicId}
              totalPoolVideos={poolCounts.total}
              unassignedPoolVideos={poolCounts.unassigned}
              loading={topicsLoading}
              error={topicsError}
              onSelect={selectTopic}
              onCreate={() => setTopicDialog({ kind: "create" })}
              onEdit={(topic) => setTopicDialog({ kind: "edit", topic })}
              onDelete={(topic) => void handleDeleteTopic(topic)}
              onRetry={reloadTopics}
            />
          ) : (
            <>
              <SourceSidebar
                sources={sources}
                selectedSourceId={effectiveSourceId}
                loading={sourcesLoading}
                error={sourcesError}
                showAllUpdates={false}
                onSelect={selectSource}
                onRetry={reloadSources}
              />
              <button type="button" className="text-button manage-sources" onClick={() => setManagerOpen(true)}>
                + 关注 / 管理博主
              </button>
            </>
          )}
        </aside>

        <main className="timeline-pane">
          {mode === "topics" ? (
            activeTopicId === "pool" ? (
              <ViewpointPoolView
                selectedContentId={contentId}
                refreshKey={dataRevision}
                onSelectContent={(cid) => selectContent(cid)}
                onAssignContent={openAssignForPoolItem}
                onCreateTopic={() => setTopicDialog({ kind: "create" })}
                onCountsLoaded={handlePoolCounts}
              />
            ) : (
              <TopicTimelineView
                topicId={activeTopicId}
                selectedContentId={contentId}
                refreshKey={dataRevision}
                onSelectContent={selectContent}
                onOpenPool={() => selectTopic("pool")}
                onBackfillStarted={() => {
                  reloadTopics();
                  queueState.reload();
                }}
              />
            )
          ) : selectedSource ? (
            <BloggerPoolView
              source={selectedSource}
              items={contentState.items}
              topics={topics}
              loading={contentState.loading}
              loadingMore={contentState.loadingMore}
              error={contentState.error}
              nextCursor={contentState.nextCursor}
              selectedId={contentId}
              onSelect={(cid) => selectContent(cid)}
              onAssignContent={openAssignForContent}
              onOpenHistoryRange={() => setHistoryRangeOpen(true)}
              onSync={() => void handleSyncSource()}
              syncing={syncingSource}
              onLoadMore={contentState.onLoadMore}
            />
          ) : (
            <section className="blogger-pool" data-testid="blogger-pool" aria-label="博主资源池">
              <div className="empty-state">
                <p>{sourcesLoading ? "正在加载博主池…" : "尚未关注任何博主"}</p>
                {!sourcesLoading && (
                  <button type="button" className="primary-button" onClick={() => setManagerOpen(true)}>
                    + 关注首位博主
                  </button>
                )}
              </div>
            </section>
          )}
        </main>

        <aside id="content-detail" className={`detail-pane ${detailOpen ? "pane-open" : ""}`} aria-label="观点详情">
          {jobsOpen ? (
            <JobCenter onSelectContent={(cid) => selectContent(cid)} />
          ) : contentId ? (
            <ContentDetail
              contentId={contentId}
              selectedViewpointId={selectedViewpointId}
              contextTopicId={mode === "topics" && activeTopicId !== "pool" ? activeTopicId : undefined}
              contextTopicName={activeTopic?.name}
              refreshKey={dataRevision}
              expanded={detailExpanded}
              onToggleExpand={() => setDetailExpanded((value) => !value)}
              onRead={onRead}
              onDeleted={onDeleted}
              onContentLoaded={contentState.patchItem}
              onOpenJobs={() => setJobsOpen(true)}
              onAssignViewpointTopic={openAssignForViewpoint}
            />
          ) : (
            <div className="detail-empty">
              <span className="detail-empty-icon"><Icon name="book" size={30} /></span>
              <p className="eyebrow">观点与证据</p>
              <h2>点击任意视频节点展开详情</h2>
              <p>查看完整细分论点、原文摘要与逐字时间戳溯源，随时调整所属议题。</p>
              <span className="detail-empty-hint"><Icon name="sparkles" size={15} />每个观点都能回到原文</span>
            </div>
          )}
        </aside>
      </div>

      <footer className="app-footer">AI 归纳仅供研究，不代表事实结论或投资建议。</footer>

      {managerOpen && (
        <SourceManager
          sources={sources}
          onClose={() => setManagerOpen(false)}
          onChanged={() => {
            reloadSources();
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
            reloadSources();
            contentState.reload();
            queueState.reload();
          }}
        />
      )}
      {importOpen && (
        <ImportDialog
          onClose={() => setImportOpen(false)}
          onShowJobs={showJobs}
          onImported={() => {
            reloadSources();
            contentState.reload();
            queueState.reload();
            bumpData();
          }}
        />
      )}
      {topicDialog && (
        <CreateEditTopicDialog
          topic={topicDialog.kind === "edit" ? topicDialog.topic : null}
          seedContentId={topicDialog.kind === "create" ? topicDialog.seedContentId : undefined}
          seedViewpointId={topicDialog.kind === "create" ? topicDialog.seedViewpointId : undefined}
          initialName={topicDialog.kind === "create" ? topicDialog.initialName : undefined}
          onClose={() => setTopicDialog(null)}
          onSaved={(savedTopic, backfillJobId) => {
            setTopicDialog(null);
            bumpData();
            if (backfillJobId) queueState.reload();
            navigate(topicsPath(savedTopic.id));
          }}
        />
      )}
      {assignDialog && (
        <AssignTopicDialog
          mode={assignDialog.mode}
          targetId={assignDialog.targetId}
          targetTitle={assignDialog.targetTitle}
          selectedTopicIds={assignDialog.selectedTopicIds}
          topics={topics}
          onClose={() => setAssignDialog(null)}
          onChanged={() => {
            bumpData();
            contentState.reload();
          }}
          onCreateFromSeed={() => {
            const current = assignDialog;
            setAssignDialog(null);
            setTopicDialog({
              kind: "create",
              ...(current.mode === "content"
                ? { seedContentId: current.targetId }
                : { seedViewpointId: current.targetId }),
              initialName: current.targetTitle.slice(0, 14),
            });
          }}
        />
      )}
    </div>
  );
}
