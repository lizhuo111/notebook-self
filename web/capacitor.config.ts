import type { CapacitorConfig } from "@capacitor/cli";

const config: CapacitorConfig = {
  appId: "com.lizhuo.notebookself",
  appName: "政经观点",
  webDir: "dist",
  android: {
    allowMixedContent: process.env.CAPACITOR_ALLOW_MIXED_CONTENT === "true",
  },
  server: {
    androidScheme: "https",
  },
};

export default config;
