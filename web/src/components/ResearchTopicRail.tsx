import { useState } from "react";

import type { ResearchTopic } from "../api/types";

interface ResearchTopicRailProps {
  topics: ResearchTopic[];
  activeTopicId: string; // "pool" | topicId
  totalPoolVideos: number | null;
  unassignedPoolVideos: number | null;
  loading: boolean;
  error: string | null;
  onSelect: (topicId: string) => void;
  onCreate: () => void;
  onEdit: (topic: ResearchTopic) => void;
  onDelete: (topic: ResearchTopic) => void;
  onRetry: () => void;
}

export function ResearchTopicRail({
  topics,
  activeTopicId,
  totalPoolVideos,
  unassignedPoolVideos,
  loading,
  error,
  onSelect,
  onCreate,
  onEdit,
  onDelete,
  onRetry,
}: ResearchTopicRailProps) {
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);

  return (
    <div className="sidebar-inner topic-rail">
      <button
        type="button"
        className={`source-row topic-pool-row ${activeTopicId === "pool" ? "selected" : ""}`}
        aria-pressed={activeTopicId === "pool"}
        onClick={() => onSelect("pool")}
      >
        <span className="source-avatar">池</span>
        <span className="source-name">观点池</span>
        {totalPoolVideos !== null && <span className="count">{totalPoolVideos}</span>}
      </button>

      <div className="topic-rail-divider" />

      <div className="topic-rail-header">
        <div>
          <p className="eyebrow">研究导航</p>
          <h2>研究议题（{topics.length}）</h2>
        </div>
        <button type="button" className="secondary-button topic-rail-add" onClick={onCreate}>
          + 新建
        </button>
      </div>

      {loading && topics.length === 0 && <p className="state-message" role="status">正在加载议题…</p>}
      {error && (
        <div className="error-message" role="alert">
          <p>{error}</p>
          <button type="button" className="text-button" onClick={onRetry}>重试</button>
        </div>
      )}
      {!loading && !error && topics.length === 0 && (
        <p className="state-message">还没有研究议题。可点击「+ 新建」，或先去「观点池」挑一条感兴趣的观点一键追踪。</p>
      )}

      <div className="topic-rail-list">
        {topics.map((topic) => (
          <div className="topic-rail-item" key={topic.id}>
            <div className="topic-rail-row-wrap">
              <button
                type="button"
                className={`source-row ${activeTopicId === topic.id ? "selected" : ""}`}
                aria-pressed={activeTopicId === topic.id}
                onClick={() => onSelect(topic.id)}
              >
                <span className="source-name">{topic.name}</span>
                {topic.backfill_running ? (
                  <span className="topic-sync-tag" title="正在回扫历史观点">回扫中</span>
                ) : (
                  <span className="count">{topic.video_count}</span>
                )}
              </button>
              <div className="topic-row-actions">
                <button
                  type="button"
                  className="text-button topic-icon-btn"
                  aria-label={`编辑议题 ${topic.name}`}
                  title="编辑议题"
                  onClick={() => onEdit(topic)}
                >✎</button>
                <button
                  type="button"
                  className="text-button danger-text-button topic-icon-btn"
                  aria-label={`删除议题 ${topic.name}`}
                  title="删除议题"
                  onClick={() => setConfirmDeleteId((current) => (current === topic.id ? null : topic.id))}
                >✕</button>
              </div>
            </div>
            {confirmDeleteId === topic.id && (
              <div className="confirmation topic-delete-confirm" role="alertdialog" aria-label={`确认删除 ${topic.name}`}>
                <p>删除议题仅解除关联，视频与观点仍完整保留在「观点池」。</p>
                <div className="inline-actions">
                  <button
                    type="button"
                    className="primary-button"
                    onClick={() => {
                      setConfirmDeleteId(null);
                      onDelete(topic);
                    }}
                  >确认删除议题</button>
                  <button type="button" className="secondary-button" onClick={() => setConfirmDeleteId(null)}>取消</button>
                </div>
              </div>
            )}
          </div>
        ))}
      </div>

      {unassignedPoolVideos !== null && (
        <p className="topic-rail-tip">
          观点池中还有 <strong>{unassignedPoolVideos} 期</strong>未归入议题的视频，可随时挑选归档。
        </p>
      )}
    </div>
  );
}
