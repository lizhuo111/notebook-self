import { readFileSync } from "node:fs";
import { resolve } from "node:path";

import { describe, expect, it } from "vitest";

const styles = readFileSync(resolve(process.cwd(), "src/styles.css"), "utf8");
const rootCss = styles.match(/:root\s*\{([^}]*)\}/)?.[1];

if (!rootCss) {
  throw new Error("Could not find the :root block in styles.css");
}

const rootVariables = Object.fromEntries(
  Array.from(rootCss.matchAll(/--([\w-]+)\s*:\s*([^;]+);/g), (match) => [
    match[1],
    match[2].trim(),
  ]),
);

function rootColor(name: string): string {
  const value = rootVariables[name];
  if (!value) {
    throw new Error(`Missing --${name} in :root`);
  }
  return value;
}

function relativeLuminance(hexColor: string): number {
  const match = /^#([\da-f]{2})([\da-f]{2})([\da-f]{2})$/i.exec(hexColor);
  if (!match) {
    throw new Error(`Expected a six-digit hex color, received ${hexColor}`);
  }

  const [red, green, blue] = [match[1], match[2], match[3]].map((channel) => {
    const srgb = Number.parseInt(channel, 16) / 255;
    return srgb <= 0.04045 ? srgb / 12.92 : ((srgb + 0.055) / 1.055) ** 2.4;
  });

  return 0.2126 * red + 0.7152 * green + 0.0722 * blue;
}

function contrastRatio(firstColor: string, secondColor: string): number {
  const firstLuminance = relativeLuminance(firstColor);
  const secondLuminance = relativeLuminance(secondColor);
  const lighter = Math.max(firstLuminance, secondLuminance);
  const darker = Math.min(firstLuminance, secondLuminance);
  return (lighter + 0.05) / (darker + 0.05);
}

describe("warm paper theme", () => {
  it("defines the intended terracotta, neutral, and semantic root palette", () => {
    expect(rootVariables).toMatchObject({
      accent: "#b54c22",
      "accent-strong": "#963b17",
      "accent-soft": "#fff0e7",
      canvas: "#f6f5f2",
      ink: "#292b2a",
      muted: "#6f6c65",
      border: "#e6e2db",
      "border-strong": "#d9d3c9",
      paper: "#ffffff",
      success: "#218366",
      warning: "#8a5a16",
      "warning-soft": "#fff5df",
    });
  });

  it.each([
    { foreground: "accent", background: "paper", minimum: 4.5 },
    { foreground: "accent", background: "accent-soft", minimum: 4.5 },
    { foreground: "ink", background: "paper", minimum: 7 },
    { foreground: "muted", background: "paper", minimum: 4.5 },
    { foreground: "canvas", background: "ink", minimum: 7 },
  ])(
    "maintains at least $minimum:1 contrast between --$foreground and --$background",
    ({ foreground, background, minimum }) => {
      const ratio = contrastRatio(rootColor(foreground), rootColor(background));
      expect(ratio).toBeGreaterThanOrEqual(minimum);
    },
  );

  it("removes the legacy indigo primary colors from root variables", () => {
    const values = Object.values(rootVariables).map((value) => value.toLowerCase());
    expect(values).not.toContain("#6259d9");
    expect(values).not.toContain("#4f46bd");
  });
});

describe("WCAG contrast calculation", () => {
  it("uses relative luminance to calculate black and white contrast", () => {
    expect(relativeLuminance("#000000")).toBe(0);
    expect(relativeLuminance("#ffffff")).toBe(1);
    expect(contrastRatio("#000000", "#ffffff")).toBeCloseTo(21, 10);
  });
});
