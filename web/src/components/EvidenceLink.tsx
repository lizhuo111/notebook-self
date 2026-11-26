import type { Evidence } from "../api/types";
import { formatTimestamp, safeExternalUrl, videoTimestampUrl } from "../utils/sourceLinks";

interface EvidenceLinkProps {
  evidence: Evidence;
  platform: string;
  onLocate?: (evidence: Evidence) => void;
}

export function EvidenceLink({ evidence, platform, onLocate }: EvidenceLinkProps) {
  const source = safeExternalUrl(evidence.source_url);
  const timestamp = platform === "youtube" || platform === "bilibili"
    ? videoTimestampUrl(evidence.source_url, evidence.start_ms)
    : evidence.source_url;
  const timestampHref = safeExternalUrl(timestamp);
  const canLocate = onLocate && (evidence.transcript_segment_id !== null || evidence.paragraph_index !== null);

  return (
    <div className="evidence-item">
      <blockquote>{evidence.quote}</blockquote>
      <div className="evidence-actions">
        {canLocate && <button type="button" className="text-button" onClick={() => onLocate(evidence)}>查看原文位置</button>}
        {timestampHref && evidence.start_ms !== null && (platform === "youtube" || platform === "bilibili") && (
          <a href={timestampHref} target="_blank" rel="noreferrer noopener">从 {formatTimestamp(evidence.start_ms)} 打开原视频</a>
        )}
        {source && <a href={source} target="_blank" rel="noreferrer noopener">打开原始出处</a>}
      </div>
    </div>
  );
}
