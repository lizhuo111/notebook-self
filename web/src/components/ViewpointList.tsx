import { useState } from "react";

import type { Evidence, Viewpoint } from "../api/types";
import { EvidenceLink } from "./EvidenceLink";
import { ViewpointEditForm } from "./ViewpointEditForm";

interface ViewpointListProps {
  viewpoints: Viewpoint[];
  availableEvidence: Evidence[];
  platform: string;
  selectedViewpointId?: string;
  contextTopicId?: string;
  contextTopicName?: string;
  onLocate: (evidence: Evidence) => void;
  onChanged: () => void;
  onAssignViewpointTopic?: (viewpoint: Viewpoint) => void;
}

function ViewpointDetails({ viewpoint, platform, onLocate }: {
  viewpoint: Viewpoint;
  platform: string;
  onLocate?: (evidence: Evidence) => void;
}) {
  const [showAllEvidence, setShowAllEvidence] = useState(false);
  const visibleEvidence = showAllEvidence ? viewpoint.evidence : viewpoint.evidence.slice(0, 1);
  const hiddenEvidenceCount = Math.max(viewpoint.evidence.length - visibleEvidence.length, 0);

  return (
    <div className="viewpoint-primary">
      <div className="entry-labels">
        <span className={`tag ${viewpoint.type === "prediction" ? "prediction" : ""}`}>
          {viewpoint.type === "prediction" ? "未来研判" : "信息解读"}
        </span>
        <span className="tag">{viewpoint.topic_label}</span>
        <span className="ai-label">{viewpoint.edited_by_user ? "已由用户修订" : "AI 归纳，需核实"}</span>
      </div>
      <p className="viewpoint-statement">{viewpoint.statement}</p>
      {viewpoint.rationale && <p className="viewpoint-rationale"><strong>论据：</strong>{viewpoint.rationale}</p>}
      <dl className="viewpoint-facts">
        {viewpoint.subject.length > 0 && <><dt>涉及对象</dt><dd>{viewpoint.subject.join("、")}</dd></>}
        {viewpoint.direction && <><dt>方向</dt><dd>{viewpoint.direction}</dd></>}
        {(viewpoint.time_range_start || viewpoint.time_range_end) && (
          <><dt>时间范围</dt><dd>{viewpoint.time_range_start ?? "未指定"} 至 {viewpoint.time_range_end ?? "未指定"}</dd></>
        )}
        {viewpoint.conditions.length > 0 && <><dt>成立条件</dt><dd>{viewpoint.conditions.join("；")}</dd></>}
        {viewpoint.uncertainty && <><dt>不确定性</dt><dd>{viewpoint.uncertainty}</dd></>}
      </dl>
      <div className="viewpoint-evidence-block">
        <h3 className="evidence-heading">原视频／原文证据（{viewpoint.evidence.length}）</h3>
        {visibleEvidence.map((evidence) => (
          <EvidenceLink key={evidence.id} evidence={evidence} platform={platform} onLocate={onLocate} />
        ))}
        {viewpoint.evidence.length > 1 && (
          <button
            type="button"
            className="text-button evidence-toggle"
            aria-expanded={showAllEvidence}
            onClick={() => setShowAllEvidence((value) => !value)}
          >
            {showAllEvidence ? "收起其余证据" : `展开其余 ${hiddenEvidenceCount} 条原文证据`}
          </button>
        )}
      </div>
    </div>
  );
}

export function ViewpointList({
  viewpoints,
  availableEvidence,
  platform,
  selectedViewpointId,
  contextTopicId,
  contextTopicName,
  onLocate,
  onChanged,
  onAssignViewpointTopic,
}: ViewpointListProps) {
  const [editingId, setEditingId] = useState<string | null>(null);
  if (viewpoints.length === 0) {
    return <p className="state-message">尚无结构化观点。可在任务中心查看分析进度，或等待后台处理完成后重新加载。</p>;
  }

  const inTopic = contextTopicId
    ? viewpoints.filter((vp) => (vp.topic_ids ?? []).includes(contextTopicId))
    : viewpoints;
  const outsideTopic = contextTopicId
    ? viewpoints.filter((vp) => !(vp.topic_ids ?? []).includes(contextTopicId))
    : [];

  function renderCard(viewpoint: Viewpoint, highlighted = false) {
    const topicCount = (viewpoint.topic_ids ?? []).length;
    return (
      <article
        id={`viewpoint-${viewpoint.id}`}
        key={viewpoint.id}
        className={`viewpoint-card ${selectedViewpointId === viewpoint.id ? "selected-viewpoint" : ""} ${highlighted ? "in-context-topic" : ""}`}
        data-viewpoint-selected={selectedViewpointId === viewpoint.id}
      >
        {editingId === viewpoint.id ? (
          <ViewpointEditForm
            viewpoint={viewpoint}
            availableEvidence={availableEvidence}
            onCancel={() => setEditingId(null)}
            onSaved={() => {
              setEditingId(null);
              onChanged();
            }}
          />
        ) : (
          <>
            <ViewpointDetails viewpoint={viewpoint} platform={platform} onLocate={onLocate} />
            <div className="inline-actions viewpoint-card-actions">
              <button
                type="button"
                className="secondary-button"
                onClick={() => setEditingId(viewpoint.id)}
                disabled={viewpoint.evidence.length === 0}
              >编辑观点</button>
              {onAssignViewpointTopic && (
                <button
                  type="button"
                  className="text-button"
                  onClick={() => onAssignViewpointTopic(viewpoint)}
                >议题（{topicCount}）</button>
              )}
            </div>
            {viewpoint.evidence.length === 0 && <p className="form-note">编辑观点至少需要一条可验证证据。</p>}
          </>
        )}
      </article>
    );
  }

  return (
    <div className="viewpoint-list">
      {contextTopicId && inTopic.length > 0 && (
        <p className="detail-section-label">
          本议题「{contextTopicName ?? "当前议题"}」相关论点（{inTopic.length}）
        </p>
      )}
      {inTopic.map((vp) => renderCard(vp, Boolean(contextTopicId)))}
      {contextTopicId && outsideTopic.length > 0 && (
        <>
          <p className="detail-section-label">本期视频其他论点（{outsideTopic.length}）</p>
          {outsideTopic.map((vp) => renderCard(vp, false))}
        </>
      )}
    </div>
  );
}
