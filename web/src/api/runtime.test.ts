import { beforeEach, describe, expect, it } from "vitest";

import { apiUrl, backendHeaders, clearBackendConnection, getBackendConnection, hasBackendConnection, normalizeBackendUrl, saveBackendConnection } from "./runtime";

describe("mobile backend runtime", () => {
  beforeEach(() => clearBackendConnection());

  it("normalizes server origins without paths, credentials or query secrets", () => {
    expect(normalizeBackendUrl(" http://192.168.1.10:8765/ ")).toBe("http://192.168.1.10:8765");
    for (const invalid of [
      "file:///tmp/server",
      "https://user:password@example.com",
      "https://example.com/api?token=secret",
      "https://example.com/api/v1",
    ]) {
      expect(() => normalizeBackendUrl(invalid)).toThrow();
    }
  });

  it("persists the connection and adds only the dedicated token header", () => {
    expect(hasBackendConnection()).toBe(false);
    saveBackendConnection({ baseUrl: "http://192.168.1.10:8765", accessToken: " synthetic-token " });

    expect(getBackendConnection()).toEqual({ baseUrl: "http://192.168.1.10:8765", accessToken: "synthetic-token" });
    expect(apiUrl("/api/v1")).toBe("http://192.168.1.10:8765/api/v1");
    expect(apiUrl("/docs")).toBe("http://192.168.1.10:8765/docs");
    expect(backendHeaders()).toEqual({ "X-Notebook-Token": "synthetic-token" });
    expect(hasBackendConnection()).toBe(true);
  });
});
