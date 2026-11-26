export function safeExternalUrl(value: string | null): string | null {
  if (!value) return null;
  try {
    const url = new URL(value);
    return url.protocol === "https:" || url.protocol === "http:" ? url.href : null;
  } catch {
    return null;
  }
}

export function videoTimestampUrl(value: string, startMs: number | null): string {
  const safe = safeExternalUrl(value);
  if (!safe || startMs === null || !Number.isFinite(startMs) || startMs < 0) return value;
  const url = new URL(safe);
  url.searchParams.set("t", String(Math.floor(startMs / 1000)));
  return url.href;
}

export function formatTimestamp(startMs: number): string {
  const seconds = Math.max(0, Math.floor(startMs / 1000));
  const hours = Math.floor(seconds / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  const remainder = seconds % 60;
  return hours > 0
    ? `${String(hours).padStart(2, "0")}:${String(minutes).padStart(2, "0")}:${String(remainder).padStart(2, "0")}`
    : `${String(minutes).padStart(2, "0")}:${String(remainder).padStart(2, "0")}`;
}
