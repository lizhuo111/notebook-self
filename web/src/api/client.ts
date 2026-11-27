import type {
  ASRProvider,
  Brief,
  ContentDetail,
  ContentFilters,
  ContentPage,
  ImportedContent,
  Job,
  JobStatus,
  PlatformAuthStatus,
  PlatformName,
  SetupStatus,
  Source,
  ViewpointComparison,
  ViewpointUpdate,
  WechatImportResult,
  ZhihuAnswersImportResult,
  ZhihuImportedContent,
} from "./types";

const API_ROOT = "/api/v1";

export class ApiError extends Error {
  constructor(message: string, public readonly status: number, options?: ErrorOptions) {
    super(message, options);
    this.name = "ApiError";
  }
}

export async function apiRequest<T>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch(`${API_ROOT}${path}`, {
    credentials: "same-origin",
    ...init,
    headers: {
      Accept: "application/json",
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
  getHealth: () => apiRequest<import("./types").HealthResponse>("/health"),
  getSetup: () => apiRequest<SetupStatus>("/setup"),
  listPlatformAuth: () => apiRequest<PlatformAuthStatus[]>("/auth/platforms"),
  startPlatformLogin: (platform: PlatformName) =>
    post<PlatformAuthStatus>(`/auth/platforms/${platform}/login`, {}),
  finishPlatformLogin: (platform: PlatformName) =>
    post<PlatformAuthStatus>(`/auth/platforms/${platform}/login/complete`, {}),
  clearPlatformSession: (platform: PlatformName) =>
    apiRequest<PlatformAuthStatus>(`/auth/platforms/${platform}/session`, { method: "DELETE" }),
  getSources: () => apiRequest<Source[]>("/sources"),
  listContents: (filters: ContentFilters = {}) => apiRequest<ContentPage>(contentsPath(filters)),
  getContent: (contentId: string) => apiRequest<ContentDetail>(`/contents/${encodeURIComponent(contentId)}`),
  getBrief: (date: string) => apiRequest<Brief>(`/briefs/${encodeURIComponent(date)}`),
  refreshBrief: (date: string) => post<Job>(`/briefs/${encodeURIComponent(date)}/refresh`),
  listJobs: (status?: JobStatus) => apiRequest<Job[]>(`/jobs${status ? `?status=${status}` : ""}`),
  getJob: (jobId: string) => apiRequest<Job>(`/jobs/${encodeURIComponent(jobId)}`),
  getComparison: (viewpointId: string) =>
    apiRequest<ViewpointComparison | null>(`/viewpoints/${encodeURIComponent(viewpointId)}/comparison`),
  markRead: (contentId: string) =>
    post<{ id: string; read_at: string | null }>(`/contents/${encodeURIComponent(contentId)}/read`, {}),
  updateViewpoint: (viewpointId: string, update: ViewpointUpdate) =>
    apiRequest<import("./types").Viewpoint>(`/viewpoints/${encodeURIComponent(viewpointId)}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(update),
    }),
  reanalyzeContent: (contentId: string, force: boolean) =>
    post<Pick<Job, "id" | "kind" | "status">>(`/contents/${encodeURIComponent(contentId)}/reanalyze`, { force }),
  retryJob: (jobId: string) => post<Job>(`/jobs/${encodeURIComponent(jobId)}/retry`, {}),
  subscribeSource: (url: string, groupName: string) =>
    post<{ source_id: string; subscription_id: string; discovery_job_id: string }>("/sources", { url, group_name: groupName }),
  updateSubscription: (subscriptionId: string, update: { alias?: string | null; group_name?: string; enabled?: boolean }) =>
    apiRequest<Source>(`/subscriptions/${encodeURIComponent(subscriptionId)}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(update),
    }),
  syncSubscription: (subscriptionId: string) =>
    post<Pick<Job, "id" | "kind" | "status">>(`/subscriptions/${encodeURIComponent(subscriptionId)}/sync`, {}),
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
};
