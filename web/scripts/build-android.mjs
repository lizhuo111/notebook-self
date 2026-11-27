import { spawnSync } from "node:child_process";
import { existsSync } from "node:fs";
import { resolve } from "node:path";

const webRoot = resolve(import.meta.dirname, "..");
const projectRoot = resolve(webRoot, "..");
const localSdk = resolve(projectRoot, "tools/android-sdk");
const localJdk = resolve(projectRoot, "tools/jdk");

if (!process.env.ANDROID_HOME && existsSync(localSdk)) process.env.ANDROID_HOME = localSdk;
if (!process.env.ANDROID_SDK_ROOT && existsSync(localSdk)) process.env.ANDROID_SDK_ROOT = localSdk;
if (!process.env.JAVA_HOME && existsSync(localJdk)) process.env.JAVA_HOME = localJdk;
process.env.CAPACITOR_ALLOW_MIXED_CONTENT ??= "true";
process.env.GRADLE_USER_HOME ??= resolve(projectRoot, "tools/gradle-home");
process.env.GRADLE_OPTS ??= "-Dorg.gradle.daemon=false";

for (const command of ["node", "npm"]) {
  const result = spawnSync(command, ["--version"], { stdio: "ignore", shell: process.platform === "win32" });
  if (result.status !== 0) throw new Error(`${command} is required to build the Android app`);
}
for (const [name, path] of [["ANDROID_HOME", process.env.ANDROID_HOME], ["JAVA_HOME", process.env.JAVA_HOME]]) {
  if (!path || !existsSync(path)) throw new Error(`${name} is not configured. Run scripts/Install-AndroidTools.ps1 first.`);
}
const javaExecutable = resolve(process.env.JAVA_HOME, "bin", process.platform === "win32" ? "java.exe" : "java");
const javaVersion = spawnSync(javaExecutable, ["-version"], { encoding: "utf8" });
if (!`${javaVersion.stdout}${javaVersion.stderr}`.includes('version "21.')) {
  throw new Error("Capacitor 8 requires JDK 21. Run scripts/Install-AndroidTools.ps1 to install or upgrade it.");
}

const sync = spawnSync("npm", ["run", "android:sync"], { cwd: webRoot, stdio: "inherit", shell: process.platform === "win32" });
if (sync.status !== 0) process.exit(sync.status ?? 1);
const gradle = resolve(webRoot, "android", process.platform === "win32" ? "gradlew.bat" : "gradlew");
const command = process.platform === "win32" ? "cmd.exe" : gradle;
const args = process.platform === "win32" ? ["/d", "/c", gradle, "assembleDebug"] : ["assembleDebug"];
const build = spawnSync(command, args, {
  cwd: resolve(webRoot, "android"),
  env: process.env,
  stdio: "inherit",
  shell: false,
});
if (build.error) throw build.error;
process.exit(build.status ?? 1);
