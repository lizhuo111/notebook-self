# 议题研究台与博主池重构设计文档

状态：待用户审阅确认  
日期：2026-11-30  
分支：`feature/political-economy-insights`  
参考交互原型：`docs/prototypes/topic-workspace-prototype.html`（已通过用户确认的形态 1 v2 原型）

---

## 1. 背景、诊断与核心意图

本产品定位于**个人政经研究工作台**，底座是「视频拉取 + 本地/云端 ASR 转录 + 强逐字证据校验的 LLM 观点提取」。

对当前真实生产库（`data/insights.db`）的盘点暴露了三个根本性的产品断层：

1. **精确 `topic_key` 匹配架空了跨博主对比与前后回溯**：库内 3 位博主、18 条内容共提取出 73 条观点，但产生了 **73 个互不重复的 `topic_key`**（重复率 0%），跨博主共同主题为 0，单博主可触发前后比对的研判为 0；此外 73 条观点中仅 3 条为 `prediction`，现行仅限 `prediction` 的比对机制直接过滤了 96% 的研究内容。
2. **首页心智割裂与信息密度过低**：原默认首页把「今日简报」「视频订阅时间线」「观点主题」混在一起，既像 RSS 阅读器又像后台；而在观点流中逐条铺开细碎观点卡片，仅几期视频就需要长时间下滑，无法一眼看清演变脉络。
3. **今日简报与真实政经消费节奏错位**：按自然日发布日期强绑定、打开首页自动触发 LLM 生成，在周更/跨时区场景下既常为空白又徒耗 LLM 调用。

### 核心重构意图

把**供给层（博主资源池）**和**研究层（议题工作台）**彻底解耦：

- **主页面 = 「议题研究」**：左栏只放「观点池」与用户自定义的「研究议题」导航（增/改/删）；进入具体议题后，采用**紧凑纵向时间轴（形态 1）**且**同一视频聚合成单个紧凑节点**，只展示一句话核心主观点，点击节点再在右侧展开详细论点与原文时间戳溯源。
- **独立页面 = 「博主池」**：保留全部已关注博主的完整视频/文章卡片（不受研究议题过滤），承担扫新片、查看处理状态、按时间选段回溯历史和发现新议题的供给职责。
- **彻底下线今日简报的展示、定时调度与 LLM 生成**，把 LLM 预算集中到单篇分析、轻量议题归类与按需演变梳理上。

---

## 2. 目标、非目标与反目标

### 2.1 目标
- 用户可在左栏随时新增、编辑（名称与可选说明/关键词）、删除「研究议题」；删除议题只解除关联，绝不删除任何视频或观点。
- 提供「观点池」作为全量启发池：所有视频的观点均完整入池，不因未命中任何议题而被丢弃或藏匿；支持按视频聚合浏览、筛选“未归议题/已归议题”、一键归入已有议题或以此新建议题。
- 一条视频可以归属多个议题（底层关联粒度到单条 `viewpoint`，一条观点可多对多关联 0..N 个议题）。
- 新视频分析完成后，后台自动通过轻量 LLM 归类到已有研究议题；用户新建或更新议题后，自动回扫历史观点库归档。
- 议题详情默认以**紧凑纵向时间轴（1 期视频 = 1 个紧凑节点）**展示演变，并支持切换**按博主分组**视图、按月份/博主/含研判筛选，以及**按需点击「AI 梳理演变与分歧」**生成带观点引用的对比摘要。
- 轻度规范单条观点的标题风格与实体提取（不引入死板受控词表），过滤“讲述者/观众”等无效口语主语。
- 彻底下线「今日简报」的前端入口、后端定时调度与 LLM 调用。

### 2.2 非目标
- 不建设固定全局分类树或强制受控词表（单条观点仍保持启发式自由表达）。
- 不实现横向泳道时间轴（形态 2）。
- 不在入库阶段为每条观点自动跑“较上期转向/延续”的 LLM 判定。
- 不做多用户共享议题、协作权限或外部笔记同步。
- 不删除数据库旧 `daily_briefs` 表结构（避免破坏已有本地库兼容性）。

### 2.3 反目标（出现即视为设计失败）
- 关注议题变成采集过滤器，导致好博主的非关注主题视频被漏采、漏分析或找不到。
- 历史回扫或重新归类覆盖用户手动移除/手动添加的议题归属。
- 议题自动归类失败导致整条视频的 `analyze` 任务失败或无法在「观点池」「博主池」阅读。
- 「AI 梳理演变与分歧」强行把多位博主合并成统一“标准答案”或给出无来源引用的投资建议。
- 定时任务或前端刷新仍在后台悄悄触发今日简报的 LLM 调用。

---

## 3. 约束条件

- **数据库与迁移**：使用 SQLAlchemy + Alembic（新增迁移 `20261130_03_research_topics.py`），必须兼容 SQLite 与 PostgreSQL，不使用 SQLite 专属 SQL；对存量 `data/insights.db` 零破坏升级。
- **所有权隔离**：所有新表查询与写入均必须按 `principal.user_id` 过滤并复用 `src/repositories/access.py` 的可访问内容约束。
- **证据铁律不变**：`src/domain/evidence.py` 的逐字引文与时间戳校验规则保持原样；按需「AI 梳理演变与分歧」返回的每条要点必须引用真实存在的 `viewpoint_id`（且属于当前议题）。
- **任务队列与取消兼容**：新后台任务复用现有 `JobService` / `Worker` / `JobProgressTracker` 与任务中心 UI；本地 ASR 串行策略不变。
- **多端兼容**：前端继续兼容桌面宽屏（三栏常驻）与窄屏/Capacitor Android（抽屉式右栏详情）。

---

## 4. 方案比选与选定路线

针对“新视频自动归入议题 + 新建议题历史回扫”这一核心技术分歧，我们评估了三条路线：

| 方案 | 核心机制 | 优点 | 取舍 / 风险 |
| :--- | :--- | :--- | :--- |
| **方案一：解耦式轻量 LLM 归类（已选定）** | `analyze` 保持纯粹；完成后独立触发轻量 `classify_topics` 短任务；新建议题触发 `backfill_topic` 复用同一套归类器；演变梳理按需触发并缓存。 | 不干扰长视频分块与逐字证据校验；归类失败不影响视频入池；新入库与历史回扫共用一套代码和 Prompt；无需手工维护死板词表。 | 每期新视频增加 1 次短文本 LLM 调用（仅数百 token）。 |
| 方案二：在 `analyze` 中内联归类 | 把议题清单直接塞进每个转写 chunk 的分析 Prompt 同步输出归属。 | 少 1 次短调用。 | 长视频每个 chunk 重复传议题列表，拉高 JSON/证据校验失败率；归类出错拖垮整条视频分析；历史回扫仍需另写独立逻辑。 |
| 方案三：纯本地关键词规则归类 | 用议题名和关键词做子串匹配，归类阶段零 LLM 调用。 | 零额外费用、毫秒级生效。 | 口语视频同义表达多（如“平准基金”vs“A股流动性”），漏召回严重，长期倒逼用户手写死板词表。 |

**选定结论**：采用**方案一**。同时，关于今日简报收口：用户决定**前端移除 + 后端彻底下线定时调度与简报 LLM 调用**（保留旧表结构不破坏存量库，不删表）。

> **明确范围说明（供审阅确认）**：关闭的 LLM 仅指**今日简报（`brief`）的自动与手动 LLM 生成**；方案一所需的单篇观点分析（`analyze`）、轻量议题归类（`classify_topics` / `backfill_topic`）与用户主动点击的议题演变梳理（`synthesize`）均保持正常使用配置好的 LLM。

---

## 5. 详细设计

### 5.1 数据模型与迁移（`20261130_03_research_topics`）

1. **`research_topics` 表**
   - `id: UUID`（PK）
   - `user_id: UUID`（FK `users.id`, indexed）
   - `name: String(120)`（去除首尾空白后非空；同一用户下按 `normalized_name` 唯一）
   - `normalized_name: String(120)`（`normalize_topic(name)`，用于用户内唯一约束 `uq_research_topic_user_name`）
   - `description: Text`（默认 `""`，保存用户填写的可选说明/关键词，用于辅助 LLM 理解边界）
   - `sort_order: Integer`（默认 `0`）
   - `synthesis_summary: JSON | None`（缓存最近一次按需 AI 梳理结果：`{ items: [{ label, text, viewpoint_ids }], model, provider }`）
   - `synthesis_fingerprint: String(64) | None`（生成时的议题观点指纹）
   - `synthesis_generated_at: UTCDateTime | None`
   - `created_at`、`updated_at: UTCDateTime`

2. **`viewpoint_topics` 表（观点 ↔ 议题多对多关联 + 人工排除墓碑）**
   - `id: UUID`（PK）
   - `user_id: UUID`（FK `users.id`, indexed）
   - `viewpoint_id: UUID`（FK `viewpoints.id`, `ondelete="CASCADE"`, indexed）
   - `topic_id: UUID`（FK `research_topics.id`, `ondelete="CASCADE"`, indexed）
   - `assigned_by: String(16)`（`"ai"` | `"user"`）
   - `excluded: Boolean`（默认 `False`）
     - **核心规则**：用户把某条 AI 归类的观点从议题中移出时，不是物理删除行，而是置为 `assigned_by="user", excluded=True`；后续任何 `classify_topics` 或 `backfill_topic` 见到 `excluded=True` 的记录都**严禁重新归入**。用户再次手动加入时，改回 `assigned_by="user", excluded=False`。
   - `created_at`、`updated_at: UTCDateTime`
   - 唯一约束：`UniqueConstraint("user_id", "viewpoint_id", "topic_id", name="uq_viewpoint_topic")`
   - 联合索引：`Index("ix_viewpoint_topics_user_topic_active", "user_id", "topic_id", "excluded")`

3. **`analyses` 表新增字段**
   - `core_takeaway: Text | None`（nullable，单期视频的一句话核心主观点，约 15–32 字，用于时间轴/观点池紧凑节点标题）。
   - **存量数据回退规则**：`core_takeaway` 为空时，接口展示层按优先级自动回退：① 该视频在当前议题内首条 `prediction` 的 `topic_label`；② 首条 `viewpoint` 的 `topic_label`；③ 内容标题 `content.title`。无需重跑历史视频即可立即可用。

4. **视频重分析（Re-analyze）与删除联动（架构默认决策）**
   - 与现有 `edited_by_user` 规则保持一致：`ContentQueryService.request_reanalysis` 与 `AnalysisService._persist` 的 `force=True` 保护扩展为同时检查 `viewpoint_topics.assigned_by == "user"`；前端「重新分析」二次确认弹窗文案明确提示会覆盖人工观点修订及手动议题归属。确认覆盖后，旧 `viewpoints` 与其 `viewpoint_topics` 级联清理，生成新观点后自动入队 `classify_topics` 重新归类。
   - 软删条目（`DELETE /api/v1/contents/{id}`）保持现有机制不变；议题查询通过 `accessible_content_filters(user_id)` 自动排除已删除内容，无需物理删旧数据。

---

### 5.2 LLM Prompt 轻度规范与归类/梳理管线

#### A. 单篇 `analyze` Prompt 轻度增强（`src/adapters/llm/openai_compatible.py`）
- 保持 `AnalysisResult` 原有字段和逐字证据校验完全不变，仅做两项向后兼容增强：
  1. 可选输出顶层 `core_takeaway: str | None`（一句话提炼本期视频最核心主观点，≤ 36 字）；多 chunk 合并时取首个非空或基于各块摘要拼接前的首块主观点（若为空则走上述回退规则）。
  2. 轻度约束 `topic_label` 为“具体对象 + 角度/结论”的简明观点标题（8–20 字，仅用于人类启发阅读，不做精确匹配）；约束 `subject` 只提取真实政经/行业/资产/机构实体，禁止输出“讲述者、作者本人、观众、网友”等口语角色词。
- `AnalyzeHandler` 在 `analyze_content()` 成功落库后，检查该用户是否存在至少 1 个 `research_topics`：若存在，入队 1 条 `classify_topics` 任务（幂等键 `classify_topics:{content_id}:{topics_hash}`）。

#### B. 轻量归类器（`TopicClassificationService`）
- **输入**：
  - 用户议题清单：`[{ id, name, description }]`
  - 待归类观点批次（单次最多 30 条）：`[{ id, content_title, topic_label, statement, subject }]`
- **输出（严格 JSON + Pydantic 校验）**：
  - `{ "assignments": [{ "viewpoint_id": "...", "topic_ids": ["..."] }] }`
  - 校验所有 `viewpoint_id` 与 `topic_id` 必须来自本次输入；允许某条观点返回空 `topic_ids`（不强行硬塞）；拒绝未知 ID，忽略已存在 `assigned_by="user"`（含 `excluded=True`）的记录。
- **两种后台任务复用同一服务**：
  1. `classify_topics`：针对单条刚完成 `analyze` 的 `content_id`，将其全量观点与用户所有议题匹配；对当前内容在每个议题上按批对账——新增命中写入 `assigned_by="ai", excluded=False`，未命中的旧 `assigned_by="ai"` 记录清理，**严格保留所有 `assigned_by="user"`（含手动加入与 `excluded=True` 墓碑）**。
  2. `backfill_topic`：用户新建议题（或修改议题名称/说明后触发 `rescan=true` / 手动回扫）时入队，分批（每批 25–30 条）扫描该用户全部未删除内容的存量观点，仅针对该 `topic_id` 在**当前批次的 `viewpoint_id` 集合内**做原子对账（架构默认决策）：新命中的写入 `assigned_by="ai"`，当前批次内不再命中的旧 `assigned_by="ai", excluded=False` 记录予以清理，所有 `assigned_by="user"` 记录与 `excluded=True` 墓碑绝不改动。中途失败重试具备天然幂等性，也不会出现全量清空的中间态。
- **容错隔离**：`classify_topics` 与 `backfill_topic` 独立走 `Worker` 队列与重试策略；即使失败，视频与观点依然完整呈现在「观点池」与「博主池」，并在任务中心可见且可手动重试/移除。

#### C. 按需「AI 梳理演变与分歧」（`POST /api/v1/research-topics/{topic_id}/synthesize`）
- **触发时机**：仅当用户在议题页主动点击「AI 梳理演变」时同步/按需触发（不自动在打开页面或入库时执行）。
- **缓存与指纹**：基于该议题下当前所有有效观点（排除 `excluded=True` 与软删内容）的 `(viewpoint_id, updated_at)` 计算 SHA-256 指纹；指纹未变且 `force=false` 时直接返回缓存结果。
- **输入与输出约束**：
  - 按时间顺序输入议题下观点（带作者、发布日期、类型、标题、陈述、首条引文与时间戳）；观点过多时取最近 60 条并在结果中注明覆盖范围。
  - 输出结构化要点列表：`items: [{ label: "演变主线" | "核心共识" | "主要分歧" | "风险边界", text: str, viewpoint_ids: list[UUID] }]`。
  - **强校验**：每条要点必须引用至少 1 个属于本议题的合法 `viewpoint_id`；系统Prompt 禁止合并成单一标准答案或输出投资建议，前端明确标注「AI 归纳 · 按需生成」。

---

### 5.3 今日简报彻底下线方案

1. **调度器（`src/jobs/scheduler.py`）**：
   - 从 `Scheduler.enqueue_due()` 中彻底移除 `kind="brief"` 任务的定时入队逻辑；每日定时调度仅保留 `discover`（同步已启用博主订阅）。
2. **任务与 LLM 停用（`src/bootstrap.py`, `src/pipeline/brief.py`, `src/services/briefs.py`）**：
   - 移除 `BriefService` 中的 LLM 自动调用路径；`POST /api/v1/briefs/{brief_date}/refresh` 返回 `410 Gone`（提示“今日简报功能已下线，请使用议题研究工作台”），不再入队 `brief` 任务、不再调用 LLM。
   - `GET /api/v1/briefs/{brief_date}` 保留只读返回或直接返回 `410 Gone`（**设计决策**：统一返回 `410 Gone` 且不再在 `src/services/brief_state.py` 中执行无效标脏查询，彻底切断所有简报读写负担；数据库保留 `daily_briefs` 历史表不执行 `DROP TABLE`）。
   - `Worker` 启动或迁移时，将历史残留的 `queued` 状态 `brief` 任务标记为 `cancelled`，防止旧队列在升级后触发报错。
3. **前端清理**：
   - 删除 `DailyBrief.tsx`、`useBrief.ts` 及其在 `WorkspacePage` 中的挂载和轮询。

---

### 5.4 API 设计（`/api/v1`）

> **路由命名决策（架构默认决策）**：现有 `GET /api/v1/topics`（按 `topic_key` 聚合旧接口）在 `src/api/routes/viewpoints.py` 中已有历史调用与测试，为避免破坏旧版前端或已安装的旧 Android APK，新研究议题接口统一命名在 **`/api/v1/research-topics`** 下，旧 `GET /api/v1/topics` 保持只读兼容不删除（新前端不再调用它）。

1. **研究议题 CRUD 与回扫**
   - `GET /api/v1/research-topics`：返回用户所有研究议题列表（附带 `video_count`、`viewpoint_count`、以及 `backfill_status` 是否正在回扫）。
   - `POST /api/v1/research-topics`：`{ name, description?, seed_content_id?, seed_viewpoint_id?, auto_backfill?: true }` → 创建议题；若传入 seed 则立即以 `assigned_by="user"` 绑定，若 `auto_backfill=true` 则入队 `backfill_topic` 任务并返回 `backfill_job_id`。
   - `PATCH /api/v1/research-topics/{topic_id}`：修改 `name` / `description` / `sort_order`，可选 `rescan: bool`。
   - `DELETE /api/v1/research-topics/{topic_id}`：删除议题并级联清理 `viewpoint_topics`（不删除任何内容或观点）。
   - `POST /api/v1/research-topics/{topic_id}/backfill`：手动触发对该议题的历史观点回扫。

2. **议题内聚合视图（1 期视频 = 1 节点）与演变梳理**
   - `GET /api/v1/research-topics/{topic_id}/timeline`：支持筛选参数 `source_id`、`month`（`YYYY-MM`）、`only_predictions`、`cursor`、`limit`。
     - 返回按 `published_at DESC` 排序的**视频聚合节点列表**，每个节点包含：`content_id`, `source_id`, `source_name`, `platform`, `title`, `published_at`, `headline`（该视频在本议题的主观点标题）, `has_prediction`, `viewpoint_count`, `primary_viewpoint_id`, `topic_viewpoint_ids`, `all_viewpoint_count`, `other_topic_ids`。
     - 同时返回聚合元信息：`available_months`、`available_sources`、以及缓存的 `synthesis`（若有且未过期标记 `synthesis_stale`）。
   - `POST /api/v1/research-topics/{topic_id}/synthesize`：`{ force?: false }` → 按需生成或返回缓存的 AI 演变与分歧梳理。

3. **观点池（全量按视频紧凑聚合）与手动归属管理**
   - `GET /api/v1/pool/videos`：支持 `assignment`（`all` | `unassigned` | `assigned`）、`source_id`、`q`、`cursor`、`limit`；返回按视频聚合的紧凑条目（每条包含主观点标题、视频元数据、论点数、已挂议题列表 `topics: [{ id, name }]`）。
   - `PUT /api/v1/contents/{content_id}/research-topics/{topic_id}` / `DELETE /api/v1/contents/{content_id}/research-topics/{topic_id}`：将整期视频的全部观点快捷归入或移出某议题（写 `assigned_by="user"`；移出写 `excluded=True`）。
   - `PUT /api/v1/viewpoints/{viewpoint_id}/research-topics/{topic_id}` / `DELETE /api/v1/viewpoints/{viewpoint_id}/research-topics/{topic_id}`：在右侧详情抽屉内，对单条细分论点单独调整议题归属。

4. **博主池与现有接口复用**
   - 现有 `GET /api/v1/sources`、`GET /api/v1/contents?source_id=...`、`GET /api/v1/contents/{id}`、`POST /api/v1/sources/{id}/history/preview|analyze`、批次与任务接口全部复用；在 `ContentListItem` 与 `ContentDetail` 中补充 `core_takeaway`、处理中状态摘要（`active_job_stage` / `progress_percent`，供博主池显示“转录中 64%”）以及每条 `viewpoint` 已归属的 `topic_ids`。
   - 现有 `GET /api/v1/viewpoints` 保留并兼容，但旧 `BloggerTimeline` 里逐条研判自动请求 `/viewpoints/{id}/comparison` 的渲染逻辑从前端移除。

---

### 5.5 前端信息架构与核心页面

- **路由重构（`web/src/App.tsx`, `web/src/routes.ts`）**：
  - `/` → 重定向到 `/topics`（默认选中第一个研究议题；若用户尚无议题则默认进 `/topics/pool`）。
  - `/topics/pool` 与 `/topics/:topicId`（可选 `?content=:contentId` 打开右侧详情抽屉/栏）。
  - `/bloggers` 与 `/bloggers/:sourceId`（可选 `?content=:contentId`）。
  - 旧路由 `/timeline/all*` → 重定向 `/topics`；`/timeline/sources/:sourceId*` → 重定向 `/bloggers/:sourceId`。
- **顶栏精简**：
  - 左侧：品牌标识 + 双工作区切换器 **「议题研究」｜「博主池」**。
  - 右侧：**「导入内容」**、**「任务中心」**（带进行中角标）、**「设置」**。移除顶栏 `API 文档` 外链与 `添加来源` 重复入口（关注新博主收口到「博主池」左栏 `+ 关注`）。
- **页面 1：「议题研究」（主页面）**：
  - **左栏**：仅「观点池」入口 +「研究议题」列表（展示每个议题的视频节点数；支持 `+ 新建`、编辑名称/说明、悬停/菜单删除）。
  - **中栏（选中具体议题）**：
    - 顶部：议题标题、说明、`✦ AI 梳理演变` 按钮、`补充观点` 快捷入口；筛选栏含 `时间轴 / 按博主` 视图切换、月份筛选、博主筛选、`仅看含研判`。
    - 默认**形态 1 紧凑纵向时间轴**：按月份分隔 → 左侧日期 + 垂直时间线与博主色点 → 右侧**单视频紧凑节点**（仅展示一行核心主观点 + 博主/视频标题 + `N 论点` + `研判` 标记）。
  - **中栏（选中「观点池」）**：搜索框 + `全部 / 未归议题 / 已归议题` 筛选 + 按视频聚合的紧凑行，每行支持 `+ 归入` 弹窗（多选已有议题或 `以此新建议题`）。
  - **右栏 / 抽屉（点击任意节点展开）**：展示原视频标题与外链、Tabs（`详细论点` / `视频摘要` / `转写溯源`）；从议题进入时优先置顶并标识“本议题相关论点”，下方折叠或分区展示“本期视频其他论点”；点击 `▶ 时间戳` 跳至 `转写溯源` 并高亮对应转写段。
- **页面 2：「博主池」（独立页面）**：
  - **左栏**：全部已关注与导入来源列表（带平台、未读数）+ `+ 关注 / 管理博主`（复用 `SourceManager`）。
  - **中栏**：博主概览 + `按时间选段分析历史`（复用 `HistoryRangeDialog`）+ `立即同步` + 该博主全部视频/文章的紧凑卡片流（展示主观点/处理中实时进度、论点数、已归属议题标签及 `+ 归入` 入口）。
  - **右栏 / 抽屉**：与议题页共用同一 `ContentDetail` 组件。

---

## 6. 留给实施者的工程决策

以下细节不在架构层做死板限定，由实施计划与开发阶段结合现有代码风格自行敲定：
- 前端视觉样式的具体色值、圆角和间距（沿用 `web/src/styles.css` 现有暖纸色设计体系，并在窄屏/Android WebView 下做好抽屉适配）。
- `backfill_topic` 的每批观点数（建议 20–30 条）与任务进度文案在 `JobCenter` 中的展示样式。
- `research_topics` 编辑说明后的交互细节（弹窗内编辑或行内编辑，是否提供“保存并重新回扫历史”复选框）。
- 旧简报相关单元测试与 E2E 测试的清理或更新为 `410 Gone` 契约测试。
