import { useCallback, useEffect, useState } from "react";

import { apiClient } from "../api/client";
import type { ContentDetail as ContentDetailData, Evidence, Viewpoint } from "../api/types";
import { safeExternalUrl } from "../utils/sourceLinks";
import { TranscriptView } from "./TranscriptView";
import { ViewpointList } from "./ViewpointList";

type DetailTab = "viewpoints" | "summary" | "source";

function evidenceChoices(content: ContentDetailData): Evidence[] {
  if (content.transcript && content.transcript.segments.length > 0) {
    return content.transcript.segments.map((segment) => ({
      id: segment.id,
      evidence_key: `segment:${segment.index}`,
      transcript_segment_id: segment.id,
      paragraph_index: null,
      start_ms: segment.start_ms,
      end_ms: segment.end_ms,
      quote: segment.text,
      source_url: content.canonical_url,
    }));
  }
  return content.paragraphs.map((paragraph, index) => ({
    id: `paragraph-${index}`,
    evidence_key: `paragraph:${index}`,
    transcript_segment_id: null,
    paragraph_index: index,
    start_ms: null,
    end_ms: null,
    quote: paragraph,
    source_url: content.canonical_url,
  }));
}

interface ContentDetailProps {
  contentId: string;
  selectedViewpointId?: string;
  contextTopicId?: string;
  contextTopicName?: string;
  refreshKey?: number;
  expanded?: boolean;
  onToggleExpand?: () => void;
  onRead?: (contentId: string, sourceId: string, readAt: string | null) => void;
  onDeleted?: (contentId: string, sourceId: string, wasUnread: boolean) => void;
  onContentLoaded?: (content: ContentDetailData) => void;
  onJobCreated?: (jobId: string) => void;
  onOpenJobs?: () => void;
  onAssignViewpointTopic?: (viewpoint: Viewpoint) => void;
}

export function ContentDetail({
  contentId,
  selectedViewpointId,
  contextTopicId,
  contextTopicName,
  refreshKey = 0,
  expanded = false,
  onToggleExpand,
  onRead,
  onDeleted,
  onContentLoaded,
  onJobCreated,
  onOpenJobs,
  onAssignViewpointTopic,
}: ContentDetailProps) {
  const [content, setContent] = useState<ContentDetailData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [readError, setReadError] = useState<string | null>(null);
  const [tab, setTab] = useState<DetailTab>("viewpoints");
  const [activeEvidence, setActiveEvidence] = useState<Evidence | null>(null);
  const [confirming, setConfirming] = useState(false);
  const [confirmingDelete, setConfirmingDelete] = useState(false);
  const [reanalyzing, setReanalyzing] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [revision, setRevision] = useState(0);
  const reload = useCallback(() => setRevision((value) => value + 1), []);

  useEffect(() => {
    let active = true;
    setContent((current) => (current?.id === contentId ? current : null));
    setLoading(true);
    setError(null);
    setReadError(null);
    setConfirming(false);
    setConfirmingDelete(false);
    setNotice(null);
    setActiveEvidence(null);
    apiClient.getContent(contentId)
      .then(async (result) => {
        if (!active) return;
        let nextContent = result;
        setContent(result);
        onContentLoaded?.(result);
        if (result.unread) {
          try {
            const marked = await apiClient.markRead(contentId);
            if (active) {
              nextContent = { ...result, unread: false, read_at: marked.read_at };
              setContent(nextContent);
              onRead?.(result.id, result.source_id, marked.read_at);
            }
          } catch {
            if (active) setReadError("已读状态暂未更新，可稍后重新加载。");
          }
        }
      })
      .catch((reason: unknown) => {
        if (active) setError(reason instanceof Error ? reason.message : "内容详情加载失败");
      })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [contentId, revision, refreshKey, onRead, onContentLoaded]);

  useEffect(() => {
    if (!selectedViewpointId) return;
    setTab("viewpoints");
    document.getElementById(`viewpoint-${selectedViewpointId}`)?.scrollIntoView?.({ block: "nearest" });
  }, [content, selectedViewpointId]);

  function locate(evidence: Evidence) {
    setActiveEvidence(evidence);
    setTab("source");
  }

  async function reanalyze() {
    setReanalyzing(true);
    setError(null);
    try {
      const job = await apiClient.reanalyzeContent(contentId, true);
      setConfirming(false);
      setNotice(`已加入后台分析任务：${job.id}。完成前仍可阅读当前观点。`);
      onJobCreated?.(job.id);
    } catch (reason) {
      setNotice(reason instanceof Error ? reason.message : "无法创建分析任务，请稍后重试");
    } finally {
      setReanalyzing(false);
    }
  }

  async function remove() {
    setDeleting(true);
    setError(null);
    try {
      const result = await apiClient.deleteContent(contentId);
      setConfirmingDelete(false);
      onDeleted?.(result.id, result.source_id, result.was_unread);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "删除条目失败，请稍后重试");
    } finally {
      setDeleting(false);
    }
  }

  if (loading && !content) return <p role="status" className="state-message">正在加载内容详情…</p>;
  if (error && !content) {
    return <div data-testid={`content-detail-${contentId}`}><p role="alert" className="error-message">{error}</p><button type="button" className="secondary-button" onClick={reload}>重新加载详情</button></div>;
  }
  if (!content) return <p className="state-message">选择一条内容查看观点与证据。</p>;

  const canonicalUrl = safeExternalUrl(content.canonical_url);
  return (
    <div className="content-detail" data-testid={`content-detail-${content.id}`}>
      <p className="eyebrow">{content.source_name} · {content.content_type === "video" ? "视频" : "文章"}</p>
      <h2>{content.title}</h2>
      <div className="detail-actions">
        {canonicalUrl && <a href={canonicalUrl} target="_blank" rel="noreferrer noopener">打开原始内容</a>}
        <button type="button" className="secondary-button" onClick={() => { setConfirming(true); setConfirmingDelete(false); }}>重新分析</button>
        <button type="button" className="text-button" onClick={reload}>刷新详情</button>
        <button type="button" className="text-button danger-text-button" onClick={() => { setConfirmingDelete(true); setConfirming(false); }}>删除条目</button>
        {onToggleExpand && (
          <button
            type="button"
            className="text-button detail-expand-toggle"
            aria-pressed={expanded}
            onClick={onToggleExpand}
          >{expanded ? "恢复三栏" : "宽屏阅读观点"}</button>
        )}
      </div>
      {content.availability !== "available" && <p className="error-message">内容暂不可用：{content.availability_reason ?? "请打开原始链接核实"}</p>}
      {readError && <p role="status" className="form-note">{readError}</p>}
      {error && <p role="alert" className="error-message">{error}</p>}
      {confirmingDelete && (
        <div className="confirmation" role="alertdialog" aria-label="确认删除条目">
          <p>删除后将从资料库移除该条目及其 AI 摘要与观点，并取消关联的未完成任务；后续自动同步不会再次拉回（手动粘贴原链接可重新导入）。</p>
          <div className="inline-actions">
            <button type="button" className="primary-button" onClick={() => void remove()} disabled={deleting}>{deleting ? "正在删除…" : "确认删除条目"}</button>
            <button type="button" className="secondary-button" onClick={() => setConfirmingDelete(false)} disabled={deleting}>取消</button>
          </div>
        </div>
      )}
      {confirming && (
        <div className="confirmation" role="alertdialog" aria-label="确认重新分析">
          <p>重新分析将覆盖当前版本，包括人工修订与手动议题归属；当前版本不会保留，但原内容链接和正文／转写不变。</p>
          <div className="inline-actions">
            <button type="button" className="primary-button" onClick={reanalyze} disabled={reanalyzing}>{reanalyzing ? "正在加入任务…" : "确认覆盖并重新分析"}</button>
            <button type="button" className="secondary-button" onClick={() => setConfirming(false)} disabled={reanalyzing}>保留当前版本</button>
          </div>
        </div>
      )}
      {notice && (
        <div className="success-message" role="status">
          <span>{notice}</span>
          {onOpenJobs && (
            <button type="button" className="text-button" onClick={onOpenJobs}>前往任务中心</button>
          )}
        </div>
      )}
      <div className="detail-tabs" role="tablist" aria-label="内容研究视图">
        {([['viewpoints', '观点'], ['summary', '原文摘要'], ['source', '正文／转写']] as const).map(([value, label]) => (
          <button
            type="button"
            role="tab"
            id={`detail-tab-${value}`}
            key={value}
            aria-selected={tab === value}
            aria-controls={`detail-panel-${value}`}
            onClick={() => setTab(value)}
          >{label}</button>
        ))}
      </div>
      <div role="tabpanel" id={`detail-panel-${tab}`} aria-labelledby={`detail-tab-${tab}`}>
        {tab === "viewpoints" && (
          <ViewpointList
            viewpoints={content.viewpoints}
            availableEvidence={evidenceChoices(content)}
            platform={content.platform}
            selectedViewpointId={selectedViewpointId}
            contextTopicId={contextTopicId}
            contextTopicName={contextTopicName}
            onLocate={locate}
            onChanged={reload}
            onAssignViewpointTopic={onAssignViewpointTopic}
          />
        )}
        {tab === "summary" && (
          <section className="content-summary">
            <p className="ai-label">AI 归纳，需核实</p>
            <p>{content.analysis?.summary ?? content.summary ?? "摘要尚未生成，请在后台处理完成后查看。"}</p>
            {content.analysis && <p className="form-note">生成模型：{content.analysis.provider} / {content.analysis.model} · 摘要不是原文，也不代表事实结论。</p>}
          </section>
        )}
        {tab === "source" && <TranscriptView content={content} activeEvidence={activeEvidence} />}
      </div>
    </div>
  );
}
