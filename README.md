# 政经观点追踪（notebook-self）

一个本地优先的视频/文章资料库：通过 `yt-dlp` 获取公开内容，使用本地 FunASR 或 OpenAI 兼容接口转写，再由兼容 LLM 提取带原文证据的观点和每日简报。后端是 FastAPI + SQLite/SQLAlchemy + Alembic，前端是 React + Vite。

## Android APK 与移动端

项目使用 **Capacitor 8 + React + FastAPI** 的标准前后端分离结构。APK 复用现有研究台；视频采集、FunASR、LLM、数据库和平台会话仍在电脑或服务器后端运行，安卓端负责导入、阅读、筛选、观点与任务管理。**当前版本不是安卓离线 ASR 包，手机没有后端连接时不能完成采集或分析。** 最低支持 Android 7.0（API 24），目标 API 为 36。

### 一键安装构建工具并生成 APK

Windows 构建机无需全局安装 Android Studio。以下命令把 OpenJDK 21 和 Google 官方 Android SDK 放在 Git 忽略的 `tools/` 目录。当前 WebView 工程通过 `android.overridePathCheck=true` 支持中文项目路径；若以后引入 NDK/C++ 原生模块，应改用纯 ASCII 路径：

```powershell
.\scripts\Install-AndroidTools.ps1
npm --prefix web run android:build
```

`android:build` 会先执行前端类型检查与生产构建，再同步 Capacitor 资源并运行 Gradle `assembleDebug`。安装包输出到：

```text
web/android/app/build/outputs/apk/debug/app-debug.apk
```

构建后可验证调试签名、包名、SDK 级别、必备资源和 SHA-256：

```powershell
.\scripts\Verify-AndroidApk.ps1
```

运行 Android 单元测试和 Lint；中文路径下会临时映射 ASCII 盘符并在结束后自动解除：

```powershell
npm --prefix web run android:test
```

把 APK 复制到安卓设备，允许文件管理器安装未知来源应用后安装。也可在设备开启开发者选项和 USB 调试后执行：

```powershell
.\tools\android-sdk\platform-tools\adb.exe install -r .\web\android\app\build\outputs\apk\debug\app-debug.apk
```

日常修改后重新执行 `npm --prefix web run android:build`；需要 Android Studio 时执行 `npm --prefix web run android:open`。`android:sync` 仅构建前端并同步原生资源。调试 APK 使用 Android 标准调试签名，不等同于应用商店发布签名。

### 配置手机与后端的安全连接

在运行后端的 Windows 电脑上执行：

```powershell
.\scripts\Enable-MobileAccess.ps1
.\start.ps1
```

配置脚本生成随机 `MOBILE_ACCESS_TOKEN`，保留其他 API 密钥，并将 `HOST` 设为 `0.0.0.0`；`-LoopbackOnly` 可只启用令牌而不开放局域网监听。重复执行会保留现有令牌，只有显式传入 `-RotateToken` 才轮换。轮换后旧手机需要重新配置。脚本显示一次手机所需令牌和候选电脑地址，重启后端后生效。

首次打开 APK 时：

1. 确认电脑和手机处于同一可信网络，Windows 防火墙只允许专用网络中的 Python 入站，不要关闭防火墙。
2. 输入 `http://电脑局域网IP:8765`，不要输入手机自身的 `127.0.0.1`。
3. 输入脚本显示的访问令牌，点击“保存并测试连接”。令牌仅通过 `X-Notebook-Token` 请求头发送，不放入 URL。
4. 连接成功后进入研究台，以后启动自动复用该连接；可在“设置 / 后端连接”修改。

本机回环请求不需要令牌；非回环 API 请求必须提供正确令牌。CORS 仅允许 Capacitor 的 `https://localhost`、`capacitor://localhost` 和 `http://localhost` 来源。调试 APK 为可信局域网允许 HTTP/mixed content；Release 默认禁止明文混合内容，公网部署必须使用 HTTPS，不能仅靠 HTTP 令牌保护流量。

### Android 工程结构

- `web/capacitor.config.ts`：应用 ID、名称、Web 资源与 mixed-content 开关。
- `web/android/`：标准 Gradle/Android 工程，`minSdkVersion=24`、`target/compileSdk=36`。
- `web/scripts/build-android.mjs`：自动发现项目内 JDK/SDK，执行同步与 APK 构建。
- `web/src/api/runtime.ts`：后端地址校验、持久化和令牌请求头。
- `web/src/components/BackendConnectionGate.tsx`：首次启动连接向导。

## 临时公网访问

```powershell
.\scripts\Start-PublicServer.ps1
```

脚本使用 Cloudflare 临时隧道，不开放路由器端口，并输出公网 URL 和独立访问令牌。所有 API 请求（包括经隧道回到本机的请求）都必须携带 `X-Notebook-Token`；浏览器首次打开时输入一次令牌即可，令牌不会放进 URL。令牌仅保存在 Git 忽略的 `data/public-access/access.json`，不会修改 `.env` 或其他 API 密钥。

临时 URL 只在当前设备、后端和隧道运行时有效，重启隧道后通常会变化。请通过可信渠道分享令牌，不要将公网链接或令牌提交到仓库。关闭服务：

```powershell
.\scripts\Stop-PublicServer.ps1
```

## Windows 一键安装与启动

推荐 Windows 10/11 x64、PowerShell 5.1+、Python 3.11–3.12、Node.js 20.19+（建议当前 LTS）。本地 ASR 模型约 1.2 GiB，还需为 Python/Node 依赖、FFmpeg 和媒体预留磁盘空间。

在项目根目录打开 PowerShell：

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\setup.ps1
```

`setup.ps1` 默认会依次完成：

1. 检测 Python 3.11+ 和 Node.js/npm；缺少时给出 `winget` 安装命令，不擅自修改全局运行环境。
2. 创建并复用 `.venv`，安装 `requirements.txt` 和 `scripts/requirements-windows.txt` 中声明的依赖；已有 `web/node_modules` 经 `npm ls` 检查有效后保留复用，不存在时才按 `package-lock.json` 执行 `npm ci`，然后构建前端。
3. 仅在 `.env` 不存在时从 `.env.example` 创建它，不写入任何密钥，也不覆盖已有配置。
4. 检测 Edge/Chrome 作为平台一次登录窗口；两者都没有时安装项目专用 Chromium。下载并校验本地 FunASR 运行程序和三个 GGUF 模型；发现可用 FFmpeg 时复用，否则安装项目内的 FFmpeg。
5. 执行 Alembic `upgrade head` 初始化/迁移数据库，然后启动 API、后台 worker 和调度器。

打开 <http://127.0.0.1:8765>。API 文档位于 <http://127.0.0.1:8765/docs>，健康检查位于 <http://127.0.0.1:8765/api/v1/health>。在启动终端按 `Ctrl+C` 停止。

重复执行安装是安全的：完整 ASR 文件会跳过，已有 `.env`、数据库、媒体和任务不会清空。只想安装而不启动：

```powershell
.\setup.ps1 -NoStart
# 以后启动：
.\start.ps1
```

常用安装选项：

```powershell
.\setup.ps1 -NoStart -IncludeDev       # 同时安装 pytest、Playwright 等开发依赖
.\setup.ps1 -VenvPath .venv-test -NoStart
.\setup.ps1 -PythonPath C:\Path\python.exe -NodePath C:\Path\node.exe
.\setup.ps1 -SkipLocalAsr -SkipFFmpeg  # 仅适合已配置网络 ASR 的部署
.\setup.ps1 -SkipLoginBrowser          # 已有 Edge/Chrome 时可跳过浏览器检测
.\setup.ps1 -SkipFrontend              # 仅当 web/dist/index.html 已存在时用于启动
```

如果系统没有 Python，脚本会自动识别本工作区相邻 `.tools/` 中已有的便携包；也可显式指定 Python 3.11+ embeddable 包和 `get-pip.py`：

```powershell
.\setup.ps1 -PortablePythonArchive ..\.tools\python-npmmirror.zip -GetPipPath ..\.tools\get-pip.py
```

便携 Python 只安装到项目内的 `tools/python`，虚拟环境仍由 `VenvPath` 决定。首次无 pip 时，脚本会在同一流程中使用自动发现或显式指定的 `get-pip.py` 完成自举并复查 pip 可用性，不需要手工运行 `get-pip.py`。自举及依赖安装不读写共享 pip 或 virtualenv seed 缓存，避免其他 Python 环境的缓存状态影响首次部署。系统 Python 的安装引导：

```powershell
winget install --exact --id Python.Python.3.12 --scope user
winget install --exact --id OpenJS.NodeJS.LTS --scope user
```

安装后关闭并重开 PowerShell，再运行 `setup.ps1`。如果默认软件源访问缓慢，可只对当前 PowerShell 进程使用可信镜像（不要把带凭据的镜像 URL 写入版本库）：

```powershell
$env:PIP_INDEX_URL = "https://pypi.tuna.tsinghua.edu.cn/simple"
$env:NPM_CONFIG_REGISTRY = "https://registry.npmmirror.com"
.\setup.ps1
```

## ASR、FFmpeg 与 LLM 配置

编辑项目根目录的 `.env`，不要把真实密钥写进 `.env.example`、README 或脚本。`setup.ps1` 只会在 `.env` 不存在时复制完整示例，已有配置不会被覆盖。

LLM 与网络 ASR 现在使用独立配置：

- LLM：`LLM_API_KEY`、`LLM_BASE_URL`、`LLM_MODEL`、`LLM_ALLOW_ANONYMOUS`。
- 网络 ASR：`ASR_API_KEY`、`ASR_BASE_URL`、`ASR_MODEL`、`ASR_ALLOW_ANONYMOUS`。
- 为兼容旧部署，未设置对应的专用密钥或 base URL 时，分别回退到 `OPENAI_API_KEY`、`OPENAI_BASE_URL`；专用值优先。模型仍由 `LLM_MODEL`、`ASR_MODEL` 独立指定。
- 两个匿名开关默认都是 `false`。无密钥且对应开关为 `false` 时，该能力的调用会明确报配置错误；只有明确设为 `true` 才允许匿名请求。不要填写 `dummy`、`sk-test` 等伪密钥绕过校验。
- 匿名开关只适用于非官方 OpenAI 兼容端点；`api.openai.com` 始终需要真实密钥。可选超时分别为 `LLM_TIMEOUT_SECONDS=120`、`ASR_TIMEOUT_SECONDS=600` 秒。
- `LLM_ANALYSIS_ATTEMPTS=2` 表示每个分析 chunk 包含首次请求在内最多尝试 2 次，可配置范围为 1–5。只有模型 JSON/schema、空内容或证据校验失败才用同一请求重试；HTTP 和系统错误不会进入紧密重试循环。每次返回都会立即核对当前 chunk 的证据 ID 和规范化逐字引文，不会改写引文、放宽结构或丢弃无效观点；所有 chunk 成功后才写入数据库。
- base URL 按服务商要求填写，不能假设所有服务都以 `/v1` 结尾。

### 本地 ASR（默认）

```dotenv
ASR_PROVIDER=local
FUNASR_ROOT=asr
```

本地转写不需要 API 密钥。独立安装/修复运行程序和模型：

```powershell
.\scripts\Install-LocalASR.ps1                 # 运行程序 + 全部模型
.\scripts\Install-LocalASR.ps1 -ModelsOnly
.\scripts\Install-LocalASR.ps1 -RuntimeOnly
```

运行程序来自 FunASR 官方 `runtime-llamacpp-v0.2.1` Windows x64 release；zip 固定校验 SHA-256 `b8f2b8f241b57921d82d64068d9b5695629779f3db5f3205a730cb3810232bb4`。模型来自 ModelScope 官方 `FunAudioLLM/Fun-ASR-Nano-GGUF` 和 `FunAudioLLM/fsmn-vad-GGUF`，脚本同时校验官方公布的长度和 SHA-256。下载使用同目录 `.part` 文件断点续传；已完整文件跳过，校验不通过时不会静默接受。`-Force` 可显式重新校验并修复安装资源，不会影响数据库或媒体。

音频转换需要 FFmpeg 和项目组件 `asr/tools/Extract-Audio.ps1`。FFmpeg 可独立安装：

```powershell
.\scripts\Install-FFmpeg.ps1
```

安装器默认写入 `tools/ffmpeg/ffmpeg.exe`。部署脚本共用的查找器会检查进程环境变量 `FFMPEG_PATH`、项目 `tools/ffmpeg/ffmpeg.exe`、`data/tools/ffmpeg.exe`、`asr/tools/ffmpeg.exe`、本工作区相邻的 `.tools/ffmpeg/node_modules/ffmpeg-static/ffmpeg.exe`，最后检查系统 `PATH`。`start.ps1` 会把解析结果写入应用进程的 `FFMPEG_PATH` 并加入 `PATH`，使音频转换组件使用同一个可执行文件；不会修改系统环境变量。绕过 `start.ps1` 手动运行时，应先设置 `$env:FFMPEG_PATH = "C:\\path\\to\\ffmpeg.exe"`。该变量来自进程环境，不是应用 `.env` 自动加载的配置项。

### 本地全链路真实验收记录

已对公开视频 `BV1HhnM62ER1` 实际完成下载、音频提取、本地 FunASR 转写和入库：媒体时长 **7 分 21 秒**，得到 **109 个转写段**。验收数据库为 `data/real-bilibili-BV1HhnM62ER1/real.db`，原始媒体保留在同目录 `media/`。这证明该 Windows 环境下的本地 ASR 全链路可用，但不代表所有视频、硬件或网络条件都能获得相同结果。

### 网络 ASR（真实密钥）

以下示例刻意不提供密钥；取消 `# ASR_API_KEY=` 注释并在等号后填写自己的真实密钥：

```dotenv
ASR_PROVIDER=openai
# ASR_API_KEY=
ASR_BASE_URL=https://api.openai.com/v1
ASR_MODEL=whisper-1
ASR_ALLOW_ANONYMOUS=false
```

转写接口必须支持 `response_format=verbose_json` 和 `timestamp_granularities=["segment"]`，并返回真实 segment 起止时间；缺少时间戳时任务会明确失败，不会生成伪造时间戳。

### LLM（观点分析与简报，真实密钥）

取消 `# LLM_API_KEY=` 注释并填写自己的真实密钥：

```dotenv
# LLM_API_KEY=
LLM_BASE_URL=https://api.openai.com/v1
LLM_MODEL=gpt-4o-mini
LLM_ALLOW_ANONYMOUS=false
```

模型必须兼容 Chat Completions，并支持 `response_format={"type":"json_object"}`。未配置 LLM 且未明确允许匿名访问时，仍可下载和本地转写，但后续观点分析/简报任务会失败并显示配置错误。

### 已验证的公共匿名服务示例（仅限公开内容测试）

> **公共共享服务警告：** 下列服务没有 SLA，可能限流、变更或停止。Kilo free 当前限制为每 IP 每小时 200 次（以服务商后续规则为准），并可能记录提示词和输出。音频、提示词、转写与输出都会离开本机；只能上传有权公开处理的内容，不得用于私人或敏感数据。生产环境建议使用自有服务或可信服务商的真实密钥，并审查其隐私与数据处理条款。

这两个端点已做过真实小请求验证，但历史成功不代表持续可用。匿名使用时不要填写伪密钥，并移除对应专用密钥以及可能被回退发送的 `OPENAI_API_KEY`，避免把旧密钥交给公共端点。

Mozilla Speaches 中文 ASR（OpenAI 兼容转写，支持 `verbose_json` 和 segment 时间戳）：

```dotenv
ASR_PROVIDER=openai
ASR_BASE_URL=https://mozilla-ai-speaches-demo.hf.space/v1
ASR_MODEL=Systran/faster-whisper-large-v3
ASR_ALLOW_ANONYMOUS=true
```

Kilo free LLM（OpenAI 兼容 Chat Completions，支持 JSON object 输出）。免费模型一次生成过多观点时更容易产生无效引文，建议使用较小分块和有限重试：

```dotenv
LLM_BASE_URL=https://api.kilo.ai/api/gateway
LLM_MODEL=kilo-auto/free
LLM_ALLOW_ANONYMOUS=true
CHUNK_SIZE=1000
LLM_ANALYSIS_ATTEMPTS=3
```

网络验收中，Speaches 已通过项目 `TranscriptionService` 转写该公开视频的前 30 秒，得到 12 个真实时间段；Kilo 已按上述参数分析完整的 109 段本地转写，5 个分块全部通过逐字证据校验，入库 20 条观点、66 条证据并生成有效简报。结果保存在 `data/real-anonymous-kilo-full-chunk1000-BV1HhnM62ER1/real.db`。云端 ASR 没有据此声称整段 7 分 21 秒验证成功，公共免费模型也不保证每次输出都通过校验。

### 只读部署诊断

服务启动后可访问 `GET /api/v1/setup`：

```powershell
Invoke-RestMethod -Uri "http://127.0.0.1:8765/api/v1/setup"
```

该接口汇总本地 FunASR 运行程序、模型、音频转换组件、FFmpeg、LLM/网络 ASR 配置完整性及修复建议；不会返回密钥，也不会在线修改 `.env`。修改配置后需要重启服务。`connection_checked=false` 表示诊断没有主动请求外部服务，因此 `ready` 只代表本地检查通过，不等于外部服务连通或额度充足。

## 导入并跟踪目标 B 站视频

确保 `start.ps1` 正在运行。以下 PowerShell 调用会导入公开视频 `BV1HhnM62ER1`，后台任务随后执行下载、转写和分析：

```powershell
$base = "http://127.0.0.1:8765"
$body = @{ url = "https://www.bilibili.com/video/BV1HhnM62ER1/" } | ConvertTo-Json
$video = Invoke-RestMethod -Method Post -Uri "$base/api/v1/imports/video" -ContentType "application/json" -Body $body
$video

# 查看后台状态；failed 任务包含 last_error，可在修复后重试。
Invoke-RestMethod -Uri "$base/api/v1/jobs?limit=100"

# 查看转写段、观点和证据；将 id 替换为上面返回的实际 UUID。
Invoke-RestMethod -Uri "$base/api/v1/contents/$($video.id)"

# 重试某个失败任务。
# Invoke-RestMethod -Method Post -Uri "$base/api/v1/jobs/<job-id>/retry"
```

完整请求/响应结构以 `/docs` 和 `/openapi.json` 为准。B 站公开视频也可能因地区、频控、登录要求或平台策略而无法读取；遇到授权或 `412/403` 时不代表本地 ASR 失败。请只下载有权访问和处理的内容。

## 平台登录与内容采集

匿名访问优先。只有平台要求登录时，才需要打开界面右上角“设置 / 运行环境”，在“平台登录”中选择哔哩哔哩、YouTube 或知乎：

1. 点击“打开登录页”，在弹出的平台官方窗口中自行登录；应用不会读取密码或短信验证码。
2. 回到设置页点击“完成登录”。会话保存在本机 `AUTH_DIR`（默认 `data/auth`），后续元数据读取、博主发现和媒体下载自动复用，无需再次登录或复制 Cookie。
3. 平台退出登录或会话过期后，使用“重新登录”；“清除本机登录”会删除该平台的导出会话和独立浏览器资料，不影响其他平台。

会话文件不进入 API 响应、前端、URL 或日志，也不会自动读取个人日常浏览器。yt-dlp 通过内存 `CookieJar` 接收当前平台 Cookie，知乎请求同样按域名隔离；YouTube 的 Google 账号 Cookie 不会导出到视频采集会话。`data/` 已被 Git 忽略，但登录文件本机仍属敏感数据，分享备份前应先排除。界面“已保存”只说明存在未过期 Cookie，不等于平台已验证有效性。安装脚本位于 `scripts/Install-LoginBrowser.ps1`，不会修改日常浏览器配置。

媒体下载独立为 `YtDlpMediaDownloader.download(url, destination)`，B 站/YouTube 来源适配器通过组合复用它；会话存储由 `PlatformSessionStore` 独立负责，新增平台时只需扩展平台规格和来源适配器。

知乎默认按**博主名字**获取最近 20 条回答，而不是只导入一个链接：

```powershell
$body = @{ name = "异想之旅"; limit = 20 } | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri "$base/api/v1/imports/zhihu/answers" -ContentType "application/json" -Body $body
```

只有唯一昵称完全匹配时才自动选择博主，同名或无精确匹配会明确报错。回答作为文章写入并创建 `analyze` 任务，不会进入媒体下载。也保留 `POST /api/v1/imports/zhihu` 的单条回答导入。匿名博主搜索/列表可能返回 `401/403` 或权限错误，此时使用上述一次登录流程，不绕过平台验证。

真实验收中，已从公开页面确认“异想之旅”的两条回答，经名称导入 API、适配器、入库和读回得到 **2 条文章、2 个分析任务、0 个下载任务**。证据为 `data/zhihu-author-validation-20261127-100709.json`。由于匿名列表接口限制，该次网络层使用内置浏览器公开响应回放，**不是本地匿名直连成功**；公开视频 `BV1j9ykzGEsK` 则已通过独立媒体模块实际完整下载并通过 FFmpeg 解码检查。

## 数据与运行方式

- 默认数据库：`data/insights.db`；媒体和音频目录由 `DATA_DIR`、`AUDIO_DIR`、`MEDIA_DIR` 配置；平台登录会话与独立浏览器资料由 `AUTH_DIR` 配置。
- 相对路径均以项目根目录为基准。升级前备份 `data/`；安装脚本不会删除或重建现有数据库。
- `CLEANUP_MEDIA_AFTER_TRANSCRIBE=true` 会在成功转写后清理不再需要的媒体；需要保留原始下载时设为 `false`。
- `HOST` 仅允许 `127.0.0.1`、`localhost` 或 `::1`。当前本地模式没有面向公网的认证配置，不要直接暴露端口。
- 每日调度时间由 `TIMEZONE`、`SCHEDULER_HOUR`、`SCHEDULER_MINUTE` 控制；Windows 的 IANA 时区数据由 `scripts/requirements-windows.txt` 中的 `tzdata` 提供。
- 也可以手动运行：`.venv\Scripts\python.exe main.py start`、`main.py worker` 或 `main.py sync`。

## 测试与验证

首次安装开发依赖：

```powershell
.\setup.ps1 -NoStart -IncludeDev
```

后端和前端检查：

```powershell
# 浏览器端到端测试需要 Chromium；使用项目已有的便携浏览器时先设置：
$env:PLAYWRIGHT_BROWSERS_PATH = ".venv/playwright-browsers"
# 若旧便携环境已备份改名，也可直接复用其绝对路径，无需复制浏览器目录：
# $env:PLAYWRIGHT_BROWSERS_PATH = "D:\absolute\path\.venv-portable-backup\playwright-browsers"
# 没有便携浏览器时改为执行：.\.venv\Scripts\python.exe -m playwright install chromium

.\.venv\Scripts\python.exe -m pytest

npm --prefix web test -- --run
npm --prefix web run typecheck
npm --prefix web run build
```

PowerShell 脚本静态语法检查（不执行安装）：

```powershell
$failed = $false
$files = Get-ChildItem setup.ps1,start.ps1,scripts/*.ps1
foreach ($file in $files) {
    $tokens = $null; $errors = $null
    [void][Management.Automation.PSParser]::Tokenize((Get-Content -LiteralPath $file.FullName -Raw), [ref]$errors)
    if ($errors.Count) {
        $failed = $true
        $errors | ForEach-Object { Write-Host "$($file.Name): $($_.Message)" }
    }
}
if ($failed) { exit 1 }
```

标记为 `real_e2e` 的测试默认跳过，只有显式设置 `REAL_E2E=1` 并提供测试要求的输入才会访问外部服务。不要在命令行、日志或版本库中提交真实 Cookie/API 密钥。

## 常见故障

- **双击后窗口一闪而过**：在项目根目录用 PowerShell 执行，查看具体错误；只对当前进程设置 `Set-ExecutionPolicy -Scope Process Bypass` 即可。
- **`python` 打开 Microsoft Store**：系统当前只有应用执行别名。按上面的 `winget` 命令安装 Python，或使用便携包参数。
- **Vite/Node 版本错误**：安装 Node.js 20.19+；`setup.ps1` 会在安装依赖前检查版本。
- **模型下载中断**：直接重跑 `Install-LocalASR.ps1`，保留 `.part` 即可续传。最终失败信息会给出 URL 和续传文件位置；网络恢复后重试。
- **已有文件校验失败**：先备份该文件，再按错误提示移除或使用 `-Force`。脚本不会把长度为零或哈希错误的模型视为完整。
- **FFmpeg/音频转换失败**：运行 `.\scripts\Install-FFmpeg.ps1`，再确认 `asr/tools/Extract-Audio.ps1` 存在。上游 FunASR zip 不包含这个应用组件。
- **LLM 任务失败**：检查 `LLM_API_KEY`/`LLM_BASE_URL`（或旧版 `OPENAI_*` 回退）、模型是否支持 JSON object 输出以及账户额度；匿名服务必须显式设置 `LLM_ALLOW_ANONYMOUS=true`，并遵守其隐私与限流规则。base URL 是否包含 `/v1` 取决于服务商；不要在 issue 中粘贴密钥。
- **网络 ASR 提示缺少凭据**：配置 `ASR_API_KEY`/`ASR_BASE_URL`，或仅在公共匿名端点上显式设置 `ASR_ALLOW_ANONYMOUS=true`；不要用伪密钥绕过检查。
- **端口被占用**：在 `.env` 修改 `PORT`，重新执行 `start.ps1`；Web 和文档地址会按实际配置输出。
