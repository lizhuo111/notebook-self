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
  onOpenHistoryRange?: () => void;
}

function ComparisonHint({ viewpointId, topicLabel, contentId, onSelect }: {
  viewpointId: string;
  topicLabel: string;
  contentId: string;
  onSelect: (targetContentId: string, targetViewpointId?: string) => void;
}) {
  const [comparison, setComparison] = useState<ViewpointComparison | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(false);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError(false);
    apiClient.getComparison(viewpointId)
      .then((result) => { if (active) setComparison(result); })
      .catch(() => { if (active) setError(true); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [viewpointId]);

  if (loading) return <p className="comparison-hint">正在比对“{topicLabel}”同主题研判…</p>;
  if (error) return <p className="comparison-hint">观点比对暂不可用</p>;
  if (!comparison) {
    return (
      <p className="comparison-hint">
        <span className="comparison-topic">{topicLabel}</span>
        <span>无可比观点</span>
      </p>
    );
  }
  const previousQuote = comparison.previous.evidence[0]?.quote;
  const currentQuote = comparison.current.evidence[0]?.quote;
  return (
    <div className="comparison-hint">
      <p className="comparison-topic"><strong>{comparison.current.topic_label}</strong></p>
      <p><span>前期观点</span>{comparison.previous.statement}</p>
      {previousQuote && <blockquote className="comparison-quote">前期证据：{previousQuote}</blockquote>}
      <p><span>当前观点</span>{comparison.current.statement}</p>
      {currentQuote && <blockquote className="comparison-quote">本期证据：{currentQuote}</blockquote>}
      <div className="inline-actions">
        <button type="button" className="text-button" onClick={() => onSelect(contentId, comparison.current.id)}>查看前后观点</button>
        {comparison.previous.content_id !== contentId && (
          <button
            type="button"
            className="text-button"
            onClick={() => onSelect(comparison.previous.content_id, comparison.previous.id)}
          >查看前期内容</button>
        )}
      </div>
      <small>AI 比对需结合两期原文核实</small>
    </div>
  );
}

export function BloggerTimeline({ source, items, onSelect, onOpenHistoryRange, ...timelineProps }: BloggerTimelineProps) {
  return (
    <section data-testid="blogger-timeline" aria-label="博主历史">
      <div className="source-profile">
        <div className="source-profile-heading">
          <div>
            <p className="eyebrow">博主历史</p>
            <h2>{source.alias || source.name}</h2>
            <p className="muted">{source.group_name} · {source.platform} · 时间倒序</p>
          </div>
          {onOpenHistoryRange && source.syncable !== false && (
            <button type="button" className="secondary-button" onClick={onOpenHistoryRange}>
              按时间选段分析历史
            </button>
          )}
        </div>
      </div>
      <ContentTimeline {...timelineProps} items={items} onSelect={onSelect} renderItemExtra={(item) => {
        const predictions = item.viewpoints.filter((viewpoint) => viewpoint.type === "prediction");
        if (predictions.length === 0) return null;
        return (
          <div className="entry-comparison">
            {predictions.map((prediction) => (
              <ComparisonHint
                key={prediction.id}
                viewpointId={prediction.id}
                topicLabel={prediction.topic_label}
                contentId={item.id}
                onSelect={onSelect}
              />
            ))}
          </div>
        );
      }} />
    </section>
  );
}
