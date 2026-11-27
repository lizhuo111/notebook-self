import { Capacitor } from "@capacitor/core";

const BACKEND_URL_KEY = "notebook.backend-url";
const ACCESS_TOKEN_KEY = "notebook.access-token";

export interface BackendConnection {
  baseUrl: string;
  accessToken: string;
}

const memoryStorage = new Map<string, string>();

function readStorage(key: string) {
  const browserValue = typeof window === "undefined" ? null : window.localStorage?.getItem(key);
  return browserValue ?? memoryStorage.get(key) ?? "";
}

function writeStorage(key: string, value: string) {
  memoryStorage.set(key, value);
  if (typeof window !== "undefined") window.localStorage?.setItem(key, value);
}

export function clearBackendConnection() {
  memoryStorage.clear();
  if (typeof window === "undefined") return;
  window.localStorage?.removeItem(BACKEND_URL_KEY);
  window.localStorage?.removeItem(ACCESS_TOKEN_KEY);
}

export function isAndroidApp() {
  return Capacitor.getPlatform() === "android";
}

export function normalizeBackendUrl(value: string) {
  const trimmed = value.trim().replace(/\/+$/, "");
  if (!trimmed) return "";
  const parsed = new URL(trimmed);
  if (!["http:", "https:"].includes(parsed.protocol) || !parsed.hostname || parsed.username || parsed.password || parsed.search || parsed.hash) {
    throw new Error("服务地址必须是有效的 http(s) 地址，不能包含账号、查询参数或片段");
  }
  if (parsed.pathname !== "/" && parsed.pathname !== "") {
    throw new Error("服务地址只需填写主机和可选端口，不要添加路径");
  }
  return parsed.origin;
}

export function getBackendConnection(): BackendConnection {
  const configuredUrl = readStorage(BACKEND_URL_KEY) || import.meta.env.VITE_API_BASE_URL || "";
  return {
    baseUrl: configuredUrl ? normalizeBackendUrl(configuredUrl) : "",
    accessToken: readStorage(ACCESS_TOKEN_KEY),
  };
}

export function hasBackendConnection() {
  return getBackendConnection().baseUrl !== "";
}

export function validateBackendConnection(connection: BackendConnection): BackendConnection {
  const baseUrl = normalizeBackendUrl(connection.baseUrl);
  if (!baseUrl) throw new Error("请输入后端服务地址");
  const accessToken = connection.accessToken.trim();
  if (!accessToken) throw new Error("请输入后端访问令牌");
  return { baseUrl, accessToken };
}

export function saveBackendConnection(connection: BackendConnection) {
  const validated = validateBackendConnection(connection);
  writeStorage(BACKEND_URL_KEY, validated.baseUrl);
  writeStorage(ACCESS_TOKEN_KEY, validated.accessToken);
  return validated;
}

export function apiUrl(path: string, connection?: BackendConnection) {
  const { baseUrl } = connection ?? getBackendConnection();
  return `${baseUrl}${path}`;
}

export function backendHeaders(connection?: BackendConnection): Record<string, string> {
  const { baseUrl, accessToken } = connection ?? getBackendConnection();
  return baseUrl && accessToken ? { "X-Notebook-Token": accessToken } : {};
}
