import type { Brief, Content, Job, SetupComponentStatus, SetupStatus, Source, Viewpoint } from "../api/types";

export const source: Source = {
  source_id: "source-1",
  subscription_id: "subscription-1",
  platform: "youtube",
  name: "宏观观察站",
  alias: null,
  group_name: "宏观",
  enabled: true,
  canonical_url: "https://example.test/channel",
  unread_count: 1,
  last_error: null,
  last_synced_at: null,
};

export const viewpoint: Viewpoint = {
  id: "viewpoint-1",
  analysis_id: "analysis-1",
  content_id: "content-1",
  type: "prediction",
  topic_key: "流动性",
  topic_label: "流动性",
  statement: "资金环境改善仍需满足持续性条件",
  rationale: "需要观察后续资金价格",
  subject: ["流动性"],
  direction: "conditional",
  time_range_start: "2027 年",
  time_range_end: null,
  conditions: ["资金利率持续回落"],
  uncertainty: "传导节奏仍不确定",
  position: 0,
  edited_by_user: false,
  updated_at: "2026-11-26T01:00:00Z",
  evidence: [{
    id: "evidence-1",
    evidence_key: "segment:0",
    transcript_segment_id: "segment-1",
    paragraph_index: null,
    start_ms: 134000,
    end_ms: 188000,
    quote: "真正要看的是后续能否连续",
    source_url: "https://example.test/video",
  }],
};

export const content: Content = {
  id: "content-1",
  source_id: "source-1",
  source_name: "宏观观察站",
  platform: "youtube",
  title: "如何理解本轮流动性变化",
  content_type: "video",
  published_at: "2026-11-26T01:30:00Z",
  published_at_estimated: false,
  canonical_url: "https://example.test/video",
  availability: "available",
  availability_reason: null,
  summary: "重点不在单点操作，而在后续政策组合。",
  viewpoints: [viewpoint],
  unread: true,
  added_at: "2026-11-26T02:00:00Z",
  read_at: null,
};

export const brief: Brief = {
  id: "brief-1",
  brief_date: "2026-11-26",
  status: "ready",
  summary: "今日作者观点概览",
  highlights: [{
    text: "资金环境改善仍需满足持续性条件",
    viewpoint_id: "viewpoint-1",
    content_id: "content-1",
  }],
  content_ids: ["content-1"],
  content_count: 1,
  interpretation_count: 0,
  prediction_count: 1,
  is_stale: false,
  generated_at: "2026-11-26T03:00:00Z",
};

export const job: Job = {
  id: "job-1",
  kind: "brief",
  status: "queued",
  content_id: null,
  subscription_id: null,
  payload: { brief_date: "2026-11-26" },
  attempt: 1,
  run_after: "2026-11-26T03:00:00Z",
  last_error: null,
  last_failed_at: null,
  created_at: "2026-11-26T03:00:00Z",
  updated_at: "2026-11-26T03:00:00Z",
};

function setupComponent(id: string, label: string): SetupComponentStatus {
  return {
    id,
    label,
    path: `D:\\新建文件夹\\asr\\${id}`,
    available: true,
    size_bytes: 2048,
    detail: "文件存在且非空；尚未执行程序或加载模型",
  };
}

export const setupStatus: SetupStatus = {
  status: "ready",
  configuration: {
    read_only: true,
    online_update_supported: false,
    env_file: ".env",
    restart_required_for_env_changes: true,
    loopback_only: true,
    check_scope: "local_files_and_environment",
  },
  asr: {
    default_provider: "local",
    default_provider_ready: true,
    local: {
      ready: true,
      root: "D:\\新建文件夹\\asr",
      runtime: setupComponent("funasr_runtime", "llama-funasr-cli"),
      models: [
        setupComponent("funasr_model_encoder", "FunASR Encoder"),
        setupComponent("funasr_model_decoder", "Qwen3 0.6B"),
        setupComponent("funasr_model_vad", "FSMN VAD"),
      ],
      audio_converter: {
        kind: "windows_powershell",
        ready: true,
        script: setupComponent("audio_converter_script", "Extract-Audio.ps1"),
        powershell: setupComponent("powershell", "Windows PowerShell"),
        ffmpeg: setupComponent("ffmpeg", "FFmpeg"),
      },
    },
    openai: {
      configured: true,
      credential_configured: false,
      model: "Systran/faster-whisper-large-v3",
      base_url: "https://mozilla-ai-speaches-demo.hf.space/v1",
      base_url_valid: true,
      connection_checked: false,
      anonymous: true,
    },
  },
  llm: {
    configured: true,
    credential_configured: true,
    model: "kilo-auto/free",
    base_url: "https://api.kilo.ai/api/gateway",
    base_url_valid: true,
    connection_checked: false,
    anonymous_allowed: false,
  },
  recommendations: [],
};
