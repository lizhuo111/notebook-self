# P0 / P1 系统性修复进度追踪

> 本文档用于记录 `notebook-self` 从架构稳定性、数据一致性、产品闭环与体验层面推进 **P0 / P1** 逐项修复的实时进度。若执行中断，接续 Agent 可直接读取本文档的“当前进度”与各任务明细继续推进。

## 全局原则

1. **逐项修复、逐项验证**：每次只聚焦一个子项，改完立即运行对应单元/回归测试以及全量检查，保证对其他模块零回归。
2. **优雅、鲁棒、可扩展、模块化**：抽离清晰边界与复用组件，避免补丁堆叠与重复代码。
3. **向后兼容**：不破坏现有 API 契约、数据库迁移与已通过的测试基线。

## 当前进度总览

| 编号 | 优先级 | 模块 | 状态 | 备注 |
| :--- | :---: | :--- | :---: | :--- |
| P0-0 | P0 | 前置4项（yt-dlp早停、useBrief刷新与退避、CORS/401顺序与fail-closed、连接表单先测后存） | ✅ 已完成 | 221 后端 + 110 前端测试通过 |
| P0-1 | P0 | 任务队列优先级调度与按 SLA 分池并发 | ✅ 已完成 | `brief`/`analyze` 独立 `interactive` 池 + 优先级抢占 |
| P0-2 | P0 | SQLite WAL/`busy_timeout` 与多 Worker 独立 `worker_id` | ✅ 已完成 | 文件库 WAL+5s busy_timeout，每线程独立租约 ID |
| P0-3 | P0 | 来源体系闭环（非订阅来源展示、准确全局未读数、禁同步 `legacy`） | ✅ 已完成 | 侧边栏纳管导入来源并准确累加未读数，禁止同步不可同步平台 |
| P0-4 | P0 | 详情页局部乐观已读更新与切换失败隔离 | ✅ 已完成 | 原地已读更新不重置分页，切换失败不残留旧内容 |
| P0-5 | P0 | 重新订阅/扩大回溯、订阅错误粘滞、更换 ASR、早期非终态回看 | ✅ 已完成 | 全面解除同步、订阅与重转写状态死锁 |
| P1-1 | P1 | 观点/主题一等公民（主题聚合视图、类型筛选、多研判对比与两期证据） | ✅ 已完成 | 新增 `/topics` & `/viewpoints`、`TopicExplorer` 与完整两期证据对比 |
| P1-2 | P1 | 配置连通性在线测试（LLM / 网络 ASR 一键验证） | ✅ 已完成 | 新增 `POST /api/v1/setup/probe` 与按需验证 UI |
| P1-3 | P1 | 前端架构韧性（ErrorBoundary、全局 401 恢复、数据同步事件总线、远程令牌管理） | ✅ 已完成 | 全局错误边界、401 自动退回重连、观点/任务跨组件事件同步 |
| P1-4 | P1 | 任务中心关联内容跳转、退避可见性、简报实时计数/时区统一与定时防竞态 | ✅ 已完成 | 任务展示内容标题/来源与退避详情，简报实时统计与时区对齐，定时简报等流水线完成 |
| P1-5 | P1 | 后端结构化脱敏日志与 `RuntimeHealth` 自愈 | ✅ 已完成 | 新增 `logging_config.py` 轮转脱敏日志，`RuntimeHealth` 恢复自愈 |
| P1-6 | P1 | 统一 FFmpeg 探测与跨平台纯 Python 音频转换器 | ✅ 已完成 | 抽离 `ffmpeg.py`，解除 PowerShell 强依赖并对齐 `Start-PublicServer.ps1` |

---

## 详细修复日志

### P0-0（前置已完成）
- **改动文件**：`src/adapters/sources/ytdlp.py`, `src/api/app.py`, `src/api/deps.py`, `src/config.py`, `web/src/hooks/useBrief.ts`, `web/src/api/runtime.ts`, `web/src/api/client.ts`, `web/src/components/BackendConnectionForm.tsx` 及对应测试。
- **验证**：后端 221 passed，前端 110 passed，`tsc --noEmit && vite build` 通过。

### P0-1：任务队列优先级调度与按 SLA 分池并发
- **改动文件**：`src/jobs/service.py`, `main.py`, `tests/test_jobs.py`, `tests/test_runtime.py`。
- **设计要点**：`JobService.claim()` 增加 `KIND_PRIORITY`（`brief > analyze > discover > download > transcribe`）；`main.py` 拆分 `interactive`（`brief`/`analyze`）、`general`（`discover`/`download`）与 `transcribe-*` 独立工作池，互不阻塞。
- **验证**：`test_jobs.py` + `test_runtime.py` 16 passed。

### P0-2：SQLite 并发稳态与多 Worker 独立租约
- **改动文件**：`src/db/session.py`, `src/config.py`, `main.py`, `tests/test_runtime.py`。
- **设计要点**：文件 SQLite 连接自动启用 `PRAGMA journal_mode=WAL`、`busy_timeout=5000`、`synchronous=NORMAL`；`build_worker_threads()` 为每个池线程分配独立 `Worker` 实例与唯一 `worker_id`，并尊重 `settings.local_asr_concurrency`。
- **验证**：`test_runtime.py` + `test_migrations.py` + `test_jobs.py` 20 passed。

### P0-3：统一来源体系与未读闭环
- **改动文件**：`src/schemas/sources.py`, `src/services/sources.py`, `src/api/routes/sources.py`, `main.py`, `web/src/api/types.ts`, `web/src/components/SourceManager.tsx`, `web/src/components/SourceSidebar.tsx`, `tests/test_source_api.py`, `web/src/components/SourceManager.test.tsx`。
- **设计要点**：`SourceView` 增加 `subscribed`/`syncable` 与可空 `subscription_id`；`list_sources()` 纳入用户库中非订阅的导入来源（`group_name="导入来源"`），使侧边栏和“全部更新”未读总数完整准确；`sync_subscription()` 与 CLI/UI 禁止对不可同步平台（如 `legacy`）发起同步。
- **验证**：后端 34 passed，前端 12 passed，`tsc && vite build` 通过。

### P0-4：详情页局部乐观已读更新与切换失败隔离
- **改动文件**：`web/src/components/ContentDetail.tsx`, `web/src/hooks/useContents.ts`, `web/src/api/hooks.ts`, `web/src/pages/WorkspacePage.tsx`, `web/src/components/ContentDetail.test.tsx`。
- **设计要点**：仅在 `result.unread === true` 时调用 `markRead`，通过 `markItemRead` / `decrementUnread` 原地乐观更新，不再清空重置时间线与分页；切换 `contentId` 时立即清除旧 `content`，防止加载失败张冠李戴；重新分析后保留成功通知并提供“前往任务中心”跳转。
- **验证**：前端 20 文件 113 passed，`tsc --noEmit && vite build` 通过。

### P0-5：重新订阅/扩大回溯、错误粘滞、更换 ASR、早期非终态回看
- **改动文件**：`src/services/sources.py`, `src/services/media.py`, `tests/test_sources.py`。
- **设计要点**：
  - 重新订阅时自动重新启用、扩大 `lookback_days` 时重置 `last_published_at`/`next_cursor`，并以活跃任务去重替代永久固定 `resubscribe` key；
  - `SourceService._view` 仅展示晚于 `last_synced_at` 的失败任务错误；
  - 视频重复导入显式更换 `asr_provider` 时在原任务已结束后新排下载/转写任务；
  - `discover_subscription` 对 7 天内处于 `live` 或 `detail_error` 的条目保留游标下界，避免被更晚视频越过漏抓。
- **验证**：后端全量 231 passed。

### P1-1：观点/主题一等公民与完整两期证据对比
- **改动文件**：`src/schemas/viewpoints.py`, `src/services/viewpoints.py`, `src/api/routes/viewpoints.py`, `web/src/api/types.ts`, `web/src/api/client.ts`, `web/src/components/BloggerTimeline.tsx`, `web/src/components/TopicExplorer.tsx`, `web/src/pages/WorkspacePage.tsx`, `tests/test_viewpoint_api.py`, `web/src/components/BloggerTimeline.test.tsx`, `web/src/components/TopicExplorer.test.tsx`。
- **设计要点**：新增 `GET /api/v1/topics` 与 `GET /api/v1/viewpoints`（批量加载证据、严格用户隔离），加固 `compare()` 的库权限隔离与同时间戳回退排序；前端新增 `TopicExplorer` 跨博主主题视图（保留各自出处不强行合并），`BloggerTimeline` 对比条目下全部 `prediction` 并展示前后两期证据与前期跳转。
- **验证**：后端 8 passed，前端 8 passed，`tsc --noEmit && vite build` 通过。

### P1-2：配置连通性在线测试（LLM / 网络 ASR 一键验证）
- **改动文件**：`src/schemas/setup.py`, `src/services/setup.py`, `src/api/routes/setup.py`, `web/src/api/types.ts`, `web/src/api/client.ts`, `web/src/components/SetupPanel.tsx`, `tests/test_setup_api.py`, `web/src/components/SetupPanel.test.tsx`。
- **设计要点**：保持 `GET /api/v1/setup` 纯只读零外部请求；新增独立端点 `POST /api/v1/setup/probe` 按需探测 LLM（验证 Chat Completions + JSON 输出）和网络 ASR（验证可达与认证），异常经 `sanitize_error` 脱敏绝不泄露密钥；前端 `SetupPanel` 对应模块支持一键验证并显示延迟与结果。
- **验证**：后端 19 passed，前端 5 passed，`tsc --noEmit && vite build` 通过。

### P1-3：前端架构韧性（ErrorBoundary、全局 401 恢复、事件总线与远程令牌管理）
- **改动文件**：`web/src/api/events.ts`, `web/src/components/ErrorBoundary.tsx`, `web/src/api/client.ts`, `web/src/App.tsx`, `web/src/components/BackendConnectionGate.tsx`, `web/src/hooks/useBrief.ts`, `web/src/components/JobCenter.tsx`, `web/src/pages/WorkspacePage.tsx`, `web/src/components/SetupPanel.tsx`, `web/src/components/ErrorBoundary.test.tsx`, `web/src/components/BackendConnectionGate.test.tsx`, `web/src/components/DailyBrief.test.tsx`。
- **设计要点**：新增类型安全事件总线 `appEvents`（`unauthorized` / `brief-invalidated` / `jobs-settled`）；根部包裹 `ErrorBoundary` 防止白屏；`BackendConnectionGate` 监听全局 401 并在 Android 启动时后台验证 Token；观点编辑和后台任务完成自动联动简报、时间线与来源未读数；远程令牌 Web 访问可在 `SetupPanel` 管理/清除令牌。
- **验证**：前端全量 22 文件 120 passed，`tsc --noEmit && vite build` 通过。

### P1-4：任务中心可追溯性、简报实时计数与定时防竞态
- **改动文件**：`src/schemas/contents.py`, `src/services/content_queries.py`, `src/api/routes/jobs.py`, `src/schemas/briefs.py`, `src/services/briefs.py`, `src/jobs/scheduler.py`, `src/jobs/service.py`, `web/src/api/types.ts`, `web/src/components/JobCenter.tsx`, `web/src/components/DailyBrief.tsx`, `web/src/pages/WorkspacePage.tsx`, `tests/test_brief_api.py`, `tests/test_jobs.py`, `web/src/components/JobCenter.test.tsx`。
- **设计要点**：
  - `JobView` 批量关联 `content_title` 与 `source_name`（零 N+1），前端支持点击“查看关联内容”并在自动重试退避期明确展示失败原因和下次重试时间；
  - `BriefService.get()` 在 `missing` 状态也实时从数据库计算当日计数，`BriefHighlight` 附带 `source_name`，`BriefView` 返回后端配置 `timezone` 供前端对齐；
  - 07:00 调度简报延迟 2 分钟且在 `JobService._claimable()` 中等待同用户活跃同步/分析流水线完成（最多等 30 分钟），手动 `brief-refresh:` 则立即高优执行。
- **验证**：后端 29 passed，前端 16 passed，`tsc --noEmit && vite build` 通过。

### P1-5：后端结构化脱敏日志与 `RuntimeHealth` 自愈
- **改动文件**：`src/logging_config.py`, `src/services/health.py`, `src/jobs/worker.py`, `src/api/app.py`, `main.py`, `web/src/api/types.ts`, `web/src/components/ServiceStatus.tsx`, `tests/test_runtime.py`。
- **设计要点**：新增 `src/logging_config.py`（支持自动脱敏 API Key/Cookie/Authorization 并按 5MiB×3 轮转输出到 `data/logs/app.log`），在 API、Worker 任务起止耗时与循环异常中接入日志；`RuntimeHealth` 新增 `healthy`/`consecutive_failures`/`record_success`，任务成功或连续健康循环后自动自愈。
- **验证**：后端 21 passed，前端 `ServiceStatus` 2 passed，`tsc --noEmit && vite build` 通过。

### P1-6：统一 FFmpeg 探测与跨平台纯 Python 音频转换器
- **改动文件**：`src/adapters/media/ffmpeg.py`, `src/adapters/asr/local_funasr.py`, `src/services/setup.py`, `scripts/Start-PublicServer.ps1`, `tests/test_asr_providers.py`, `tests/test_setup_api.py`。
- **设计要点**：新建 `src/adapters/media/ffmpeg.py` 统一维护跨平台 `find_ffmpeg()`（完整覆盖 `FFMPEG_PATH`/`FFMPEG_BIN`/`tools/ffmpeg`/`data/tools`/`asr/tools`/工作区 `.tools`/`PATH`）和纯 Python `FFmpegAudioExtractor`；`LocalFunASRProvider` 优先使用 `FFmpegAudioExtractor` 解除 PowerShell 强依赖（保留 `WindowsAudioExtractor` 兼容）；`SetupService` 与 `Start-PublicServer.ps1` 复用统一探测路径。
- **验证**：后端单元测试 239 passed，e2e（`test_pipeline.py` + `test_recovery.py`）4 passed，前端 22 文件 121 passed，`tsc --noEmit && vite build` 通过。

---

## 最终全量回归基线（P0 + P1 全部完成）
- 后端单元测试：`.venv/Scripts/python.exe -m pytest tests/ --ignore=tests/e2e -q` → **239 passed**
- 后端管线与恢复 E2E：`.venv/Scripts/python.exe -m pytest tests/e2e/test_pipeline.py tests/e2e/test_recovery.py -q` → **4 passed**
- 前端单元测试：`npm test -- --run` → **22 test files / 121 passed**
- 前端类型检查与生产构建：`npm run build` (`tsc --noEmit && vite build`) → **通过**

---

## 阶段二：代码结构重构进度（R1–R5）

> 前置保护提交：`95a41f3` (`chore: checkpoint P0/P1 fixes before structural refactoring`)

| 编号 | 顺序 | 模块 | 状态 | 备注 |
| :---: | :---: | :--- | :---: | :--- |
| R1 | Step 1 | 建立 `src/core/`、`src/repositories/access.py`、`src/domain/evidence.py` + 消除列表 N+1 | ✅ 已完成 | 0 反向依赖，权限收口唯一真相源，240 passed |
| R4 | Step 2 | 统一领域异常 `src/core/errors.py` 与 FastAPI 全局错误映射 | ✅ 已完成 | 唯一 `AppError` 处理器，路由瘦身，240+4 passed |
| R2 | Step 3 | 消除导入期全局副作用，收敛组合根到 `bootstrap.py` | ✅ 已完成 | 惰性 `session.py`，`Settings` 全链路显式注入，242+4 passed |
| R3 | Step 4 | 拆分 `src/services/sources/` 与 `src/adapters/sources/zhihu/` | 🔄 进行中 | 拆分两大 600 行上帝模块 |
| R5 | Step 5 | 拆分 `ImportDialog.tsx`（已委派 Codex 并行）+ 清理僵尸代码 | 🔄 进行中 | 前端拆分并行进行，后端清理待 Step 5 |


