import { useEffect, useRef } from "react";

import type { ContentDetail, Evidence } from "../api/types";
import { formatTimestamp } from "../utils/sourceLinks";
import { EvidenceLink } from "./EvidenceLink";

interface TranscriptViewProps {
  content: ContentDetail;
  activeEvidence: Evidence | null;
}

export function TranscriptView({ content, activeEvidence }: TranscriptViewProps) {
  const container = useRef<HTMLDivElement>(null);
  const isVideo = content.content_type === "video";
  const segments = content.transcript?.segments ?? [];
  const paragraphs = content.paragraphs.length > 0
    ? content.paragraphs
    : content.body_text?.split(/\r?\n\s*\r?\n/) ?? [];

  useEffect(() => {
    container.current?.querySelector<HTMLElement>("[data-evidence-active='true']")?.scrollIntoView({ block: "center" });
  }, [activeEvidence]);

  return (
    <div ref={container} className="source-text">
      {activeEvidence && <aside aria-label="当前证据"><EvidenceLink evidence={activeEvidence} platform={content.platform} /></aside>}
      {isVideo && segments.map((segment) => (
        <section
          id={`transcript-segment-${segment.id}`}
          key={segment.id}
          className="source-paragraph"
          data-evidence-active={activeEvidence?.transcript_segment_id === segment.id || (
            activeEvidence?.transcript_segment_id == null && activeEvidence?.evidence_key === `segment:${segment.index}`
          )}
        >
          <h3>{formatTimestamp(segment.start_ms)}</h3>
          <p>{segment.text}</p>
        </section>
      ))}
      {!isVideo && paragraphs.map((paragraph, index) => (
        <section
          id={`article-paragraph-${index}`}
          key={index}
          className="source-paragraph"
          data-evidence-active={activeEvidence?.paragraph_index === index || (
            activeEvidence?.paragraph_index == null && activeEvidence?.evidence_key === `paragraph:${index}`
          )}
        >
          <h3>第 {index + 1} 段</h3>
          <p>{paragraph}</p>
        </section>
      ))}
      {isVideo && !content.transcript && <p className="state-message">转写尚未完成，可在任务中心查看处理进度或失败原因。</p>}
      {!isVideo && paragraphs.length === 0 && <p className="state-message">尚无正文或可用段落。</p>}
      <p className="form-note">原始{isVideo ? "转写" : "正文"}不会因观点编辑而改变；转写可能包含识别错误。</p>
    </div>
  );
}
