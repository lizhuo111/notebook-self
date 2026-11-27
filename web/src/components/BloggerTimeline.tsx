import { useEffect, useState } from "react";

import { apiClient } from "../api/client";
import type { Content, Source, ViewpointComparison } from "../api/types";
import { ContentTimeline } from "./ContentTimeline";

interface BloggerTimelineProps {
  source: Source;
  items: Content[];
  loading: boolean;
  loadingMore: boolean;
  error: string | null;
  nextCursor: string | null;
  selectedId?: string;
  contentType?: string;
  onContentType?: (contentType: string) => void;
  onSelect: (contentId: string, viewpointId?: string) => void;
  onLoadMore: () => void;
}

function ComparisonHint({ viewpointId, onSelect }: {
  viewpointId: string;
  onSelect: (comparison: ViewpointComparison) => void;
}) {
  const [comparison, setComparison] = useState<ViewpointComparison | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(false);

  useEffect(() => {
    let active = true;
    setLoading(true);
    apiClient.getComparison(viewpointId)
      .then((result) => { if (active) setComparison(result); })
      .catch(() => { if (active) setError(true); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [viewpointId]);

  if (loading) return <p className="comparison-hint">正在比对同主题研判…</p>;
  if (error) return <p className="comparison-hint">观点比对暂不可用</p>;
  if (!comparison) return <p className="comparison-hint">无可比观点</p>;
  return (
    <div className="comparison-hint">
      <p><span>前期观点</span>{comparison.previous.statement}</p>
      <p><span>当前观点</span>{comparison.current.statement}</p>
      <button type="button" className="text-button" onClick={() => onSelect(comparison)}>查看前后观点</button>
      <small>AI 比对需结合两期原文核实</small>
    </div>
  );
}

export function BloggerTimeline({ source, items, onSelect, ...timelineProps }: BloggerTimelineProps) {
  return (
    <section data-testid="blogger-timeline" aria-label="博主历史">
      <div className="source-profile">
        <p className="eyebrow">博主历史</p>
        <h2>{source.alias || source.name}</h2>
        <p className="muted">{source.group_name} · {source.platform} · 时间倒序</p>
      </div>
      <ContentTimeline {...timelineProps} items={items} onSelect={onSelect} renderItemExtra={(item) => {
        const prediction = item.viewpoints.find((viewpoint) => viewpoint.type === "prediction");
        if (!prediction) return null;
        return (
          <div className="entry-comparison">
            <ComparisonHint viewpointId={prediction.id} onSelect={(comparison) => onSelect(item.id, comparison.current.id)} />
          </div>
        );
      }} />
    </section>
  );
}
