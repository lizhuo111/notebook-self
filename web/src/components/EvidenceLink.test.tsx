import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { Evidence } from "../api/types";
import { EvidenceLink } from "./EvidenceLink";
import { videoTimestampUrl } from "../utils/sourceLinks";

const articleEvidence: Evidence = {
  id: "evidence-article",
  evidence_key: "paragraph:0",
  transcript_segment_id: null,
  paragraph_index: 0,
  start_ms: null,
  end_ms: null,
  quote: "<b>文章证据</b>",
  source_url: "https://example.test/article",
};

describe("EvidenceLink", () => {
  it("supports paragraph evidence and renders untrusted HTML as text", () => {
    render(<EvidenceLink evidence={articleEvidence} platform="wechat" onLocate={vi.fn()} />);
    expect(screen.getByRole("button", { name: "查看原文位置" })).toBeInTheDocument();
    expect(screen.getByText("<b>文章证据</b>")).toBeInTheDocument();
    expect(document.querySelector("b")).toBeNull();
    expect(screen.queryByRole("link", { name: /打开原视频/ })).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "打开原始出处" })).toHaveAttribute("href", articleEvidence.source_url);
  });

  it("creates second-precision YouTube and Bilibili timestamps without rewriting articles", () => {
    expect(videoTimestampUrl("https://www.youtube.com/watch?v=abc", 134000)).toBe("https://www.youtube.com/watch?v=abc&t=134");
    expect(videoTimestampUrl("https://www.bilibili.com/video/BV1abc?t=9", 134000)).toBe("https://www.bilibili.com/video/BV1abc?t=134");
    expect(videoTimestampUrl("https://example.test/video?t=9#chapter", 134000)).toBe("https://example.test/video?t=134#chapter");
    expect(videoTimestampUrl("https://example.test/article", null)).toBe("https://example.test/article");
  });
});
