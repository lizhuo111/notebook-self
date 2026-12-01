import type {
  ASRProvider,
  BilibiliQRCode,
  BilibiliQRStatus,
  Brief,
  ContentDetail,
  ContentFilters,
  ContentPage,
  ImportedContent,
  IngestionBatch,
  Job,
  JobStatus,
  PlatformAuthStatus,
  PlatformName,
  PoolAssignmentFilter,
  PoolVideoPage,
  QueueSummary,
  RangeAnalyzeResponse,
  RangePreviewResponse,
  ResearchTopic,
  ResearchTopicMutationResponse,
  SetupProbeResult,
  SetupProbeTarget,
  SetupStatus,
  Source,
  TopicSummary,
  TopicSynthesis,
  TopicTimelineResponse,
  ViewpointComparison,
  ViewpointFeedItem,
  ViewpointType,
  ViewpointUpdate,
  WechatImportResult,
  ZhihuAnswersImportResult,
  ZhihuImportedContent,
} from "./types";
import { appEvents } from "./events";
import { apiUrl, backendHeaders, type BackendConnection } from "./runtime";

const API_ROOT = "/api/v1";

export class ApiError extends Error {
  constructor(message: string, public readonly status: number, options?: ErrorOptions) {
    super(message, options);
    this.name = "ApiError";
  }
}

export async function apiRequest<T>(
  path: string,
  init: RequestInit = {},
  connection?: BackendConnection,
): Promise<T> {
  const response = await fetch(`${apiUrl(API_ROOT, connection)}${path}`, {
    credentials: "same-origin",
    ...init,
    headers: {
      Accept: "application/json",
      ...backendHeaders(connection),
      ...init.headers,
    },
  });
  if (!response.ok) {
    let message = `请求失败（${response.status}）`;
    try {
      const error = await response.json() as { detail?: unknown };
      if (typeof error.detail === "string") message = error.detail;
    } catch {
      // The status-based message is sufficient for a non-JSON error response.
    }
    if (!connection && response.status === 401) {
      appEvents.emit("unauthorized", { message });
    }
    throw new ApiError(message, response.status);
  }
  if (response.status === 204) return undefined as T;
  try {
    return await response.json() as T;
  } catch (error) {
    throw new ApiError("服务返回了无法读取的响应", response.status, { cause: error });
  }
}

function post<T>(path: string, body?: unknown): Promise<T> {
  return apiRequest<T>(path, {
    method: "POST",
    ...(body === undefined ? {} : {
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  });
}

function contentsPath(filters: ContentFilters): string {
  const parameters = new URLSearchParams();
  if (filters.sourceId) parameters.set("source_id", filters.sourceId);
  if (filters.q) parameters.set("q", filters.q);
  if (filters.unreadOnly) parameters.set("unread_only", "true");
  if (filters.contentType) parameters.set("content_type", filters.contentType);
  if (filters.cursor) parameters.set("cursor", filters.cursor);
  if (filters.limit) parameters.set("limit", String(filters.limit));
  const query = parameters.toString();
  return `/contents${query ? `?${query}` : ""}`;
}

export const apiClient = {
  getHealth: (connection?: BackendConnection) =>
    apiRequest<import("./types").HealthResponse>("/health", {}, connection),
  getSetup: () => apiRequest<SetupStatus>("/setup"),
  probeSetup: (target: SetupProbeTarget) => post<SetupProbeResult>("/setup/probe", { target }),
  listPlatformAuth: () => apiRequest<PlatformAuthStatus[]>("/auth/platforms"),
  startPlatformLogin: (platform: PlatformName) =>
    post<PlatformAuthStatus>(`/auth/platforms/${platform}/login`, {}),
  finishPlatformLogin: (platform: PlatformName) =>
    post<PlatformAuthStatus>(`/auth/platforms/${platform}/login/complete`, {}),
  clearPlatformSession: (platform: PlatformName) =>
    apiRequest<PlatformAuthStatus>(`/auth/platforms/${platform}/session`, { method: "DELETE" }),
  createBilibiliQRCode: () => post<BilibiliQRCode>("/auth/platforms/bilibili/qrcode", {}),
  pollBilibiliQRCode: (loginId: string) =>
    apiRequest<BilibiliQRStatus>(`/auth/platforms/bilibili/qrcode/${encodeURIComponent(loginId)}`),
  getSources: () => apiRequest<Source[]>("/sources"),
  listContents: (filters: ContentFilters = {}) => apiRequest<ContentPage>(contentsPath(filters)),
  getContent: (contentId: string) => apiRequest<ContentDetail>(`/contents/${encodeURIComponent(contentId)}`),
  getBrief: (date: string) => apiRequest<Brief>(`/briefs/${encodeURIComponent(date)}`),
  refreshBrief: (date: string) => post<Job>(`/briefs/${encodeURIComponent(date)}/refresh`),
  listJobs: (status?: JobStatus) => apiRequest<Job[]>(`/jobs${status ? `?status=${status}` : ""}`),
  getQueueSummary: () => apiRequest<QueueSummary>("/jobs/summary"),
  getJob: (jobId: string) => apiRequest<Job>(`/jobs/${encodeURIComponent(jobId)}`),
  listBatches: (limit = 20) => apiRequest<IngestionBatch[]>(`/batches?limit=${limit}`),
  stopBatch: async (batchId: string, options: { rollback?: boolean; force?: boolean } = {}) => {
    const result = await post<IngestionBatch>(`/batches/${encodeURIComponent(batchId)}/stop`, {
      rollback: Boolean(options.rollback),
      force: Boolean(options.force),
    });
    appEvents.emit("jobs-settled", { completedCount: 1 });
    if (options.rollback) appEvents.emit("brief-invalidated", {});
    return result;
  },
  getComparison: (viewpointId: string) =>
    apiRequest<ViewpointComparison | null>(`/viewpoints/${encodeURIComponent(viewpointId)}/comparison`),
  listTopics: (limit?: number) =>
    apiRequest<TopicSummary[]>(`/topics${limit ? `?limit=${limit}` : ""}`),
  listViewpoints: (filters: {
    topicKey?: string;
    type?: ViewpointType;
    sourceId?: string;
    q?: string;
    limit?: number;
  } = {}) => {
    const parameters = new URLSearchParams();
    if (filters.topicKey) parameters.set("topic_key", filters.topicKey);
    if (filters.type) parameters.set("type", filters.type);
    if (filters.sourceId) parameters.set("source_id", filters.sourceId);
    if (filters.q) parameters.set("q", filters.q);
    if (filters.limit) parameters.set("limit", String(filters.limit));
    const query = parameters.toString();
    return apiRequest<ViewpointFeedItem[]>(`/viewpoints${query ? `?${query}` : ""}`);
  },
  markRead: (contentId: string) =>
    post<{ id: string; read_at: string | null }>(`/contents/${encodeURIComponent(contentId)}/read`, {}),
  deleteContent: async (contentId: string) => {
    const result = await apiRequest<{ id: string; source_id: string; deleted: boolean; was_unread: boolean }>(
      `/contents/${encodeURIComponent(contentId)}`,
      { method: "DELETE" },
    );
    appEvents.emit("brief-invalidated", { contentId });
    return result;
  },
  updateViewpoint: async (viewpointId: string, update: ViewpointUpdate) => {
    const updated = await apiRequest<import("./types").Viewpoint>(`/viewpoints/${encodeURIComponent(viewpointId)}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(update),
    });
    appEvents.emit("brief-invalidated", { contentId: updated.content_id });
    return updated;
  },
  reanalyzeContent: (contentId: string, force: boolean) =>
    post<Pick<Job, "id" | "kind" | "status">>(`/contents/${encodeURIComponent(contentId)}/reanalyze`, { force }),
  retryJob: (jobId: string) => post<Job>(`/jobs/${encodeURIComponent(jobId)}/retry`, {}),
  dismissJob: (jobId: string) => post<void>(`/jobs/${encodeURIComponent(jobId)}/dismiss`, {}),
  subscribeSource: (url: string, groupName: string, lookbackDays = 7) =>
    post<{ source_id: string; subscription_id: string; discovery_job_id: string }>("/sources", {
      url,
      group_name: groupName,
      lookback_days: lookbackDays,
    }),
  updateSubscription: (subscriptionId: string, update: { alias?: string | null; group_name?: string; enabled?: boolean }) =>
    apiRequest<Source>(`/subscriptions/${encodeURIComponent(subscriptionId)}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(update),
    }),
  syncSubscription: (subscriptionId: string) =>
    post<Pick<Job, "id" | "kind" | "status">>(`/subscriptions/${encodeURIComponent(subscriptionId)}/sync`, {}),
  previewSourceHistory: (sourceId: string, startDate: string, endDate: string, limit = 60) =>
    post<RangePreviewResponse>(`/sources/${encodeURIComponent(sourceId)}/history/preview`, {
      start_date: startDate,
      end_date: endDate,
      limit,
    }),
  analyzeSourceHistory: (
    sourceId: string,
    startDate: string,
    endDate: string,
    selectedUrls?: string[],
    asrProvider?: ASRProvider,
  ) =>
    post<RangeAnalyzeResponse>(`/sources/${encodeURIComponent(sourceId)}/history/analyze`, {
      start_date: startDate,
      end_date: endDate,
      ...(selectedUrls ? { selected_urls: selectedUrls } : {}),
      ...(asrProvider ? { asr_provider: asrProvider } : {}),
    }),
  importVideo: (url: string, provider?: ASRProvider) =>
    post<import("./types").VideoImportedContent>("/imports/video", {
      url,
      ...(provider ? { asr_provider: provider } : {}),
    }),
  importWechat: (urls: string[]) => post<WechatImportResult[]>("/imports/wechat", { urls }),
  importZhihu: (url: string) => post<ZhihuImportedContent>("/imports/zhihu", { url }),
  importZhihuAnswers: (name: string) =>
    post<ZhihuAnswersImportResult>("/imports/zhihu/answers", { name, limit: 20 }),
  importLocal: (body: FormData) => apiRequest<ImportedContent>("/imports/local", { method: "POST", body }),
  listResearchTopics: () => apiRequest<ResearchTopic[]>("/research-topics"),
  createResearchTopic: (payload: {
    name: string;
    description?: string;
    seedContentId?: string;
    seedViewpointId?: string;
    autoBackfill?: boolean;
  }) =>
    post<ResearchTopicMutationResponse>("/research-topics", {
      name: payload.name,
      description: payload.description ?? "",
      ...(payload.seedContentId ? { seed_content_id: payload.seedContentId } : {}),
      ...(payload.seedViewpointId ? { seed_viewpoint_id: payload.seedViewpointId } : {}),
      auto_backfill: payload.autoBackfill ?? true,
    }),
  updateResearchTopic: (
    topicId: string,
    payload: { name?: string; description?: string; sortOrder?: number; rescan?: boolean },
  ) =>
    apiRequest<ResearchTopicMutationResponse>(`/research-topics/${encodeURIComponent(topicId)}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        ...(payload.name !== undefined ? { name: payload.name } : {}),
        ...(payload.description !== undefined ? { description: payload.description } : {}),
        ...(payload.sortOrder !== undefined ? { sort_order: payload.sortOrder } : {}),
        rescan: Boolean(payload.rescan),
      }),
    }),
  deleteResearchTopic: (topicId: string) =>
    apiRequest<{ id: string; deleted: boolean }>(`/research-topics/${encodeURIComponent(topicId)}`, {
      method: "DELETE",
    }),
  backfillResearchTopic: (topicId: string) =>
    post<Job>(`/research-topics/${encodeURIComponent(topicId)}/backfill`, {}),
  getResearchTopicTimeline: (
    topicId: string,
    filters: { sourceId?: string; month?: string; onlyPredictions?: boolean; cursor?: string; limit?: number } = {},
  ) => {
    const parameters = new URLSearchParams();
    if (filters.sourceId) parameters.set("source_id", filters.sourceId);
    if (filters.month) parameters.set("month", filters.month);
    if (filters.onlyPredictions) parameters.set("only_predictions", "true");
    if (filters.cursor) parameters.set("cursor", filters.cursor);
    if (filters.limit) parameters.set("limit", String(filters.limit));
    const query = parameters.toString();
    return apiRequest<TopicTimelineResponse>(
      `/research-topics/${encodeURIComponent(topicId)}/timeline${query ? `?${query}` : ""}`,
    );
  },
  synthesizeResearchTopic: (topicId: string, force = false) =>
    post<TopicSynthesis>(`/research-topics/${encodeURIComponent(topicId)}/synthesize`, { force }),
  listPoolVideos: (filters: {
    assignment?: PoolAssignmentFilter;
    sourceId?: string;
    q?: string;
    cursor?: string;
    limit?: number;
  } = {}) => {
    const parameters = new URLSearchParams();
    if (filters.assignment) parameters.set("assignment", filters.assignment);
    if (filters.sourceId) parameters.set("source_id", filters.sourceId);
    if (filters.q) parameters.set("q", filters.q);
    if (filters.cursor) parameters.set("cursor", filters.cursor);
    if (filters.limit) parameters.set("limit", String(filters.limit));
    const query = parameters.toString();
    return apiRequest<PoolVideoPage>(`/pool/videos${query ? `?${query}` : ""}`);
  },
  assignContentTopic: (contentId: string, topicId: string) =>
    apiRequest<{ content_id: string; topic_id: string; assigned_viewpoints: number }>(
      `/contents/${encodeURIComponent(contentId)}/research-topics/${encodeURIComponent(topicId)}`,
      { method: "PUT" },
    ),
  unassignContentTopic: (contentId: string, topicId: string) =>
    apiRequest<{ content_id: string; topic_id: string; excluded_viewpoints: number }>(
      `/contents/${encodeURIComponent(contentId)}/research-topics/${encodeURIComponent(topicId)}`,
      { method: "DELETE" },
    ),
  assignViewpointTopic: (viewpointId: string, topicId: string) =>
    apiRequest<{ viewpoint_id: string; topic_id: string; excluded: boolean }>(
      `/viewpoints/${encodeURIComponent(viewpointId)}/research-topics/${encodeURIComponent(topicId)}`,
      { method: "PUT" },
    ),
  unassignViewpointTopic: (viewpointId: string, topicId: string) =>
    apiRequest<{ viewpoint_id: string; topic_id: string; excluded: boolean }>(
      `/viewpoints/${encodeURIComponent(viewpointId)}/research-topics/${encodeURIComponent(topicId)}`,
      { method: "DELETE" },
    ),
};
