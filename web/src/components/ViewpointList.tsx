import { useState } from "react";

import { apiClient } from "../api/client";
import type { Evidence, Viewpoint, ViewpointComparison } from "../api/types";
import { EvidenceLink } from "./EvidenceLink";
import { ViewpointEditForm } from "./ViewpointEditForm";

interface ViewpointListProps {
  viewpoints: Viewpoint[];
  availableEvidence: Evidence[];
  platform: string;
  selectedViewpointId?: string;
  onLocate: (evidence: Evidence) => void;
  onChanged: () => void;
}

function ViewpointDetails({ viewpoint, platform, onLocate, compact = false }: {
  viewpoint: Viewpoint;
  platform: string;
  onLocate?: (evidence: Evidence) => void;
  compact?: boolean;
}) {
  const [showAllEvidence, setShowAllEvidence] = useState(false);
  const visibleEvidence = showAllEvidence ? viewpoint.evidence : viewpoint.evidence.slice(0, 1);
  const hiddenEvidenceCount = Math.max(viewpoint.evidence.length - visibleEvidence.length, 0);

  return (
    <div className={compact ? "viewpoint-compact" : "viewpoint-primary"}>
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

function Comparison({ viewpoint, platform, onLocate }: {
  viewpoint: Viewpoint;
  platform: string;
  onLocate: (evidence: Evidence) => void;
}) {
  const [comparison, setComparison] = useState<ViewpointComparison | null>(null);
  const [open, setOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function toggle() {
    if (open) {
      setOpen(false);
      return;
    }
    setOpen(true);
    setLoading(true);
    setError(null);
    try {
      setComparison(await apiClient.getComparison(viewpoint.id));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "观点比对暂不可用");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="detail-comparison">
      <button type="button" className="text-button comparison-toggle" onClick={toggle} aria-expanded={open}>
        {open ? "收起前后观点回溯" : "查看前后观点"}
      </button>
      {open && loading && <p className="muted">正在比对同主题观点…</p>}
      {open && error && <p className="error-message" role="alert">{error}</p>}
      {open && !loading && !error && !comparison && <p className="muted">暂无可比对的前期研判。</p>}
      {open && comparison && (
        <div className="comparison-columns">
          <section className="comparison-card">
            <h3>前期观点回溯</h3>
            <ViewpointDetails viewpoint={comparison.previous} platform={platform} compact />
          </section>
          <section className="comparison-card">
            <h3>本期观点</h3>
            <ViewpointDetails viewpoint={comparison.current} platform={platform} onLocate={onLocate} compact />
          </section>
        </div>
      )}
    </div>
  );
}

export function ViewpointList({ viewpoints, availableEvidence, platform, selectedViewpointId, onLocate, onChanged }: ViewpointListProps & { availableEvidence: Evidence[] }) {
  const [editingId, setEditingId] = useState<string | null>(null);
  if (viewpoints.length === 0) {
    return <p className="state-message">尚无结构化观点。可在任务中心查看分析进度，或等待后台处理完成后重新加载。</p>;
  }
  return (
    <div className="viewpoint-list">
      {viewpoints.map((viewpoint) => (
        <article
          id={`viewpoint-${viewpoint.id}`}
          key={viewpoint.id}
          className={`viewpoint-card ${selectedViewpointId === viewpoint.id ? "selected-viewpoint" : ""}`}
          data-viewpoint-selected={selectedViewpointId === viewpoint.id}
        >
          {editingId === viewpoint.id ? (
            <ViewpointEditForm viewpoint={viewpoint} availableEvidence={availableEvidence} onCancel={() => setEditingId(null)} onSaved={() => {
              setEditingId(null);
              onChanged();
            }} />
          ) : (
            <>
              <ViewpointDetails viewpoint={viewpoint} platform={platform} onLocate={onLocate} />
              <button type="button" className="secondary-button" onClick={() => setEditingId(viewpoint.id)} disabled={viewpoint.evidence.length === 0}>编辑观点</button>
              {viewpoint.evidence.length === 0 && <p className="form-note">编辑观点至少需要一条可验证证据。</p>}
              {viewpoint.type === "prediction" && <Comparison viewpoint={viewpoint} platform={platform} onLocate={onLocate} />}
            </>
          )}
        </article>
      ))}
    </div>
  );
}
