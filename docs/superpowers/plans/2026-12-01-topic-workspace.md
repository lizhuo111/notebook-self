# Topic Workspace & Blogger Pool Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Refactor `notebook-self` into a dual-workspace research app — a Research Topics workspace (with a full Viewpoint Pool and Form 1 compact vertical video-aggregated timeline) plus a standalone Blogger Pool — backed by decoupled lightweight LLM topic classification/backfill and on-demand synthesis, while completely retiring Daily Brief scheduling and LLM generation.

**Architecture:** Keep `analyze` pure on verbatim-evidence extraction while adding nullable `analyses.core_takeaway` and soft prompt normalization. Introduce `research_topics` and `viewpoint_topics` (many-to-many with `assigned_by` and `excluded` user tombstones) under `/api/v1/research-topics` and `/api/v1/pool/videos`, leaving legacy `GET /api/v1/topics` intact for older clients. Decommission Daily Brief by removing scheduler enqueues, returning `410 Gone` on `/api/v1/briefs/*`, cancelling queued `brief` jobs on migration, and removing all Daily Brief UI/polling.

**Tech Stack:** Python 3.12, FastAPI, SQLAlchemy 2.x, Alembic, Pydantic v2, pytest, React 19, TypeScript, Vite, Vitest, Testing Library.

**Spec:** `docs/superpowers/specs/2026-11-30-topic-workspace-design.md` (interactive prototype: `docs/prototypes/topic-workspace-prototype.html`)

## Global Constraints

- Database migrations must be portable across SQLite and PostgreSQL (no SQLite-only SQL), reversible, and non-destructive to existing `data/insights.db` (keep legacy `daily_briefs` table; do not drop it).
- All user-owned reads/writes must scope by `principal.user_id` and apply `accessible_content_filters(principal.user_id)` from `src/repositories/access.py`.
- Verbatim evidence validation in `src/domain/evidence.py` stays untouched; on-demand topic synthesis must validate that every cited `viewpoint_id` belongs to the topic and label output as AI summary without forcing consensus.
- Research topics must never filter ingestion or analysis; deleting a topic must never delete `Content` or `Viewpoint` rows.
- `classify_topics` / `backfill_topic` failures must never fail `analyze` or hide videos from「观点池」or「博主池」.
- Legacy `GET /api/v1/topics` stays read-only compatible; new endpoints live under `/api/v1/research-topics` and `/api/v1/pool/videos`.
- Frontend must work in both wide desktop (3-column) and narrow / Capacitor Android viewports (slide-over right detail drawer).

## Review Focus

1. **SQLite orphan rows without `PRAGMA foreign_keys=ON`:** Deleting a content item, rolling back a batch, re-analyzing a content, or deleting a topic must explicitly delete matching `viewpoint_topics` rows so no orphan links remain in SQLite. (Pinned in Tasks 1 & 4)
2. **User exclusion tombstone respected under concurrent/repeated AI scans:** Removing an AI-assigned viewpoint from a topic writes `assigned_by="user", excluded=True`; subsequent `classify_topics` and `backfill_topic` (including `rescan=true`) must never re-add it, while still pruning stale `assigned_by="ai", excluded=False` rows in the scanned batch. (Pinned in Tasks 4 & 5)
3. **Legacy `core_takeaway=None` fallback & multi-topic video aggregation:** Existing videos analyzed before this migration have `core_takeaway=None`; topic timelines and the Viewpoint Pool must fall back cleanly (`first prediction topic_label` → `first viewpoint topic_label` → `content.title`) and represent a multi-viewpoint video as exactly one node per topic while surfacing all viewpoints in the detail drawer. (Pinned in Task 4)
4. **Re-analysis guard on manual topic curation:** Calling `POST /api/v1/contents/{id}/reanalyze` with `force=false` on a video whose viewpoint text was never edited, but whose topic links contain `assigned_by="user"`, must fail with `409 Conflict` (`EditedAnalysisError`) until `force=true` is explicitly passed. (Pinned in Task 3)
5. **Zero residual Daily Brief LLM execution after upgrade:** Upgrading an existing DB with queued `brief` jobs cancels them, `Scheduler.enqueue_due()` enqueues only `discover`, and `GET/POST /api/v1/briefs/*` return `410 Gone` without calling any LLM client. (Pinned in Tasks 1 & 2)

---

### Task 1: Database Schema, ORM Models & Alembic Migration

**Files:**
- Modify: `src/db/models.py:185-235`
- Create: `alembic/versions/20261201_03_research_topics.py`
- Modify: `src/services/analysis.py:235-245`
- Modify: `src/services/content_queries.py:320-335`
- Modify: `src/services/batches.py:280-292`
- Test: `tests/test_research_topic_schema.py`

**Interfaces:**
- Consumes: `Base`, `UTCDateTime`, `utcnow`, `Analysis`, `Viewpoint`, `Job` in `src/db/models.py`.
- Produces:
  - `Analysis.core_takeaway: Mapped[str | None]`
  - `ResearchTopic(id, user_id, name, normalized_name, description, sort_order, synthesis_summary, synthesis_fingerprint, synthesis_generated_at, created_at, updated_at)`
  - `ViewpointTopic(id, user_id, viewpoint_id, topic_id, assigned_by, excluded, created_at, updated_at)`
  - Alembic revision `"20261201_03"` (`down_revision = "20261130_02"`).

- [ ] **Step 1: Write failing schema, migration, and orphan-cleanup tests**

Create `tests/test_research_topic_schema.py`:
- `test_alembic_upgrade_creates_research_topics_and_cancels_queued_brief_jobs`: upgrades a fresh temp SQLite DB to `20261130_02`, inserts a `queued` `brief` job, runs `alembic upgrade head` (`20261201_03`), asserts `research_topics` and `viewpoint_topics` tables exist, `analyses.core_takeaway` column exists, `daily_briefs` table still exists, and the queued `brief` job status is now `"cancelled"`. Also runs `downgrade 20261130_02` and re-`upgrade head`.
- `test_deleting_content_cleans_viewpoint_topics_without_sqlite_fk_pragma`: seeds `Content`, `Analysis`, `Viewpoint`, `ResearchTopic`, `ViewpointTopic`, calls `ContentQueryService.delete_content()`, asserts `select(ViewpointTopic)` returns `[]` even with SQLite foreign keys off.

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/Scripts/python.exe -m pytest tests/test_research_topic_schema.py -v`
Expected: FAIL (`ImportError` for `ResearchTopic` / `ViewpointTopic` or missing migration `20261201_03`).

- [ ] **Step 3: Add ORM models, migration, and explicit `ViewpointTopic` cleanup**

1. In `src/db/models.py`:
   - Add `core_takeaway: Mapped[str | None] = mapped_column(Text, nullable=True)` on `Analysis`.
   - Add `ResearchTopic` (`__tablename__ = "research_topics"`, `UniqueConstraint("user_id", "normalized_name", name="uq_research_topic_user_name")`).
   - Add `ViewpointTopic` (`__tablename__ = "viewpoint_topics"`, FKs to `users.id`, `viewpoints.id` `ondelete="CASCADE"`, `research_topics.id` `ondelete="CASCADE"`, `UniqueConstraint("user_id", "viewpoint_id", "topic_id", name="uq_viewpoint_topic")`, `Index("ix_viewpoint_topics_user_topic_active", "user_id", "topic_id", "excluded")`).
2. Create `alembic/versions/20261201_03_research_topics.py` (`revision = "20261201_03"`, `down_revision = "20261130_02"`):
   - Create `research_topics` and `viewpoint_topics` with indexes/constraints.
   - Add nullable `core_takeaway` column to `analyses` via `op.batch_alter_table("analyses")`.
   - Cancel queued `brief` jobs via `op.execute(sa.text("UPDATE jobs SET status='cancelled', last_error='今日简报功能已下线' WHERE kind='brief' AND status='queued'"))`.
   - Implement symmetric `downgrade()`.
3. Explicitly `session.execute(delete(ViewpointTopic).where(ViewpointTopic.viewpoint_id.in_(...)))` immediately before `delete(Evidence)` / `delete(Viewpoint)` in `src/services/analysis.py` (`_persist`), `src/services/content_queries.py` (`delete_content`), and `src/services/batches.py` (rollback).

- [ ] **Step 4: Run tests to verify pass**

Run: `.venv/Scripts/python.exe -m pytest tests/test_research_topic_schema.py tests/test_batches.py tests/test_content_queries.py -v`
Expected: All PASS.

- [ ] **Step 5: Commit**

```bash
git add src/db/models.py alembic/versions/20261201_03_research_topics.py src/services/analysis.py src/services/content_queries.py src/services/batches.py tests/test_research_topic_schema.py
git commit -m "feat: add research topics schema, migration, and cascade cleanup"
```

---

### Task 2: Decommission Daily Brief (Scheduler, LLM, API `410 Gone`, No-op `brief_state`)

**Files:**
- Modify: `src/core/errors.py`
- Modify: `src/jobs/scheduler.py:70-82`
- Modify: `src/services/brief_state.py`
- Modify: `src/services/briefs.py`
- Modify: `src/api/routes/briefs.py`
- Modify: `src/pipeline/brief.py`
- Modify: `src/bootstrap.py:130-152`
- Modify: `tests/test_briefs.py`, `tests/test_brief_api.py`, `tests/test_foundation.py`, `tests/e2e/test_pipeline.py`

**Interfaces:**
- Consumes: `AppError` in `src/core/errors.py`.
- Produces:
  - `FeatureDisabledError(AppError)` with `status_code = 410`.
  - `GET /api/v1/briefs/{brief_date}` and `POST /api/v1/briefs/{brief_date}/refresh` both return `410 Gone` (`{"detail": "今日简报功能已下线，请使用议题研究工作台"}`) without calling LLM or enqueuing jobs.
  - `Scheduler.enqueue_due()` enqueues only `discover` jobs (never `brief`).
  - `brief_state.invalidate_for_content(...)` is a safe no-op.

- [ ] **Step 1: Write/update failing tests asserting Daily Brief is retired**

Update `tests/test_briefs.py` and `tests/test_brief_api.py`:
- `test_scheduler_does_not_enqueue_brief_jobs`: asserts `Scheduler.enqueue_due()` returns only `kind == "discover"` jobs.
- `test_brief_endpoints_return_410_without_invoking_llm`: asserts both `GET /api/v1/briefs/2026-12-01` and `POST /api/v1/briefs/2026-12-01/refresh` return HTTP `410`, enqueue 0 jobs, and never invoke any LLM provider.
- `test_brief_service_generate_raises_disabled_without_calling_provider`: asserts calling `BriefService.generate()` or `BriefService.request_refresh()` raises `FeatureDisabledError` and provider call count is `0`.

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/Scripts/python.exe -m pytest tests/test_briefs.py tests/test_brief_api.py -v`
Expected: FAIL (currently returns `200`/`202` and enqueues `brief` jobs).

- [ ] **Step 3: Decommission Daily Brief across scheduler, service, routes, and bootstrap**

1. Add `class FeatureDisabledError(AppError): status_code = 410` in `src/core/errors.py`.
2. Remove the `for user in ... enqueue(..., "brief", ...)` block from `src/jobs/scheduler.py`.
3. Turn `invalidate_for_content()` in `src/services/brief_state.py` into an immediate `return None` no-op (keep signature for callers).
4. In `src/services/briefs.py`, make `get()`, `request_refresh()`, and `generate()` raise `FeatureDisabledError("今日简报功能已下线，请使用议题研究工作台")` without instantiating or invoking any LLM client.
5. In `src/pipeline/brief.py`, make `BriefHandler.__call__` immediately mark/cancel or return cleanly without calling LLM (so any stray job never invokes an LLM).
6. Update `tests/test_foundation.py` and `tests/e2e/test_pipeline.py` where old brief generation assertions exist so they assert brief retirement / `410` instead.

- [ ] **Step 4: Run backend test suite to verify pass**

Run: `.venv/Scripts/python.exe -m pytest tests/test_briefs.py tests/test_brief_api.py tests/test_foundation.py tests/e2e/test_pipeline.py -v`
Expected: All PASS.

- [ ] **Step 5: Commit**

```bash
git add src/core/errors.py src/jobs/scheduler.py src/services/brief_state.py src/services/briefs.py src/pipeline/brief.py tests/test_briefs.py tests/test_brief_api.py tests/test_foundation.py tests/e2e/test_pipeline.py
git commit -m "feat: decommission daily brief scheduling, API, and LLM calls"
```

---

### Task 3: Soft Prompt Normalization, `core_takeaway` Persistence & `reanalyze` Manual-Topic Guard

**Files:**
- Modify: `src/schemas/analysis.py:116-120`
- Modify: `src/schemas/viewpoints.py`
- Modify: `src/schemas/contents.py:19-82`
- Modify: `src/adapters/llm/openai_compatible.py:32-47`
- Modify: `src/services/analysis.py:94-126, 204-250`
- Modify: `src/services/content_queries.py:155-265, 273-305, 380-430`
- Test: `tests/test_analysis_schema.py`, `tests/test_content_queries.py`

**Interfaces:**
- Consumes: `Analysis.core_takeaway`, `ViewpointTopic` from Task 1.
- Produces:
  - `AnalysisResult.core_takeaway: str | None = None`
  - `AnalysisView.core_takeaway: str | None = None`
  - `ViewpointView.topic_ids: list[UUID] = Field(default_factory=list)`
  - `ContentListItem.core_takeaway: str | None = None`, `active_job_stage: str | None = None`, `active_job_progress: int | None = None`, `topic_ids: list[UUID] = Field(default_factory=list)`
  - `AnalysisService._has_manual_customizations(principal, content_id) -> bool` (true when either `Viewpoint.edited_by_user == True` OR any `ViewpointTopic.assigned_by == "user"` exists for that content).

- [ ] **Step 1: Write failing tests for `core_takeaway`, `topic_ids`, live job status, and manual-topic reanalysis guard**

In `tests/test_analysis_schema.py` & `tests/test_content_queries.py`:
- `test_analysis_persists_core_takeaway_and_merges_first_non_empty`: runs `AnalysisService.analyze_content()` with fake provider returning `core_takeaway="保证金降至80%，理论打开4000亿空间"` and asserts `Analysis.core_takeaway` is saved and exposed via `ContentQueryService.get_detail()`.
- `test_reanalyze_blocked_when_manual_topic_assignment_exists_without_force`: creates a content with unedited viewpoints (`edited_by_user=False`) and one `ViewpointTopic(assigned_by="user", excluded=False)` (and separately `excluded=True`); asserts `request_reanalysis(..., force=False)` and `analyze_content(..., force=False)` raise `EditedAnalysisError`, while `force=True` succeeds and clears old `ViewpointTopic` rows.
- `test_content_list_exposes_active_job_stage_progress_and_topic_ids`: creates a content with a running `transcribe` job + progress tracker `(percent=64, label="正在转录")` and asserts `list_contents()` returns `active_job_stage="正在转录"`, `active_job_progress=64`, and active (non-excluded) `topic_ids`.

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/Scripts/python.exe -m pytest tests/test_analysis_schema.py tests/test_content_queries.py -v`
Expected: FAIL on missing fields / guard not triggered.

- [ ] **Step 3: Implement schema fields, prompt update, persistence, and guard**

1. Add `core_takeaway: str | None = None` to `AnalysisResult` (blank normalized to `None`), merge first non-empty `core_takeaway` in `AnalysisService._merge()`, and persist `analysis.core_takeaway = result.core_takeaway`.
2. Update `SYSTEM_PROMPT` in `src/adapters/llm/openai_compatible.py`:
   - Add optional top-level `core_takeaway` (≤ 36 chars, one-sentence headline of this piece's core point; `null` if unavailable).
   - Guide `topic_label` to be concise (8–20 chars, concrete subject + angle, for human reading).
   - Guide `subject` to contain only concrete political/economic/asset/industry/institution entities (exclude speaker filler words like `"讲述者"`, `"作者本人"`, `"观众"`, `"网友"`).
   - Bump `prompt_version = "analysis-v2"`.
3. Extend `AnalysisService._has_edited_viewpoint` / `_persist` and `ContentQueryService.request_reanalysis` to check both `Viewpoint.edited_by_user.is_(True)` and `ViewpointTopic.assigned_by == "user"` for the content.
4. Batch-load active (`excluded == False`) `ViewpointTopic` rows and active (`queued`/`running`) `Job` + `JobProgressTracker` snapshots in `ContentQueryService.list_contents()` and `get_detail()` (zero N+1 queries) to populate `ViewpointView.topic_ids`, `ContentListItem.core_takeaway`, `ContentListItem.topic_ids`, `active_job_stage`, and `active_job_progress`.

- [ ] **Step 4: Run tests to verify pass**

Run: `.venv/Scripts/python.exe -m pytest tests/test_analysis_schema.py tests/test_content_queries.py tests/test_analysis.py -v`
Expected: All PASS.

- [ ] **Step 5: Commit**

```bash
git add src/schemas/analysis.py src/schemas/viewpoints.py src/schemas/contents.py src/adapters/llm/openai_compatible.py src/services/analysis.py src/services/content_queries.py tests/test_analysis_schema.py tests/test_content_queries.py
git commit -m "feat: add core_takeaway, soft prompt guidance, and manual-topic reanalyze guard"
```

---

### Task 4: Research Topics CRUD, Viewpoint Pool Aggregation & Compact Video Timeline Service + Routes

**Files:**
- Create: `src/schemas/research_topics.py`
- Create: `src/services/research_topics.py`
- Create: `src/api/routes/research_topics.py`
- Modify: `src/bootstrap.py`
- Modify: `src/api/app.py`
- Test: `tests/test_research_topics.py`, `tests/test_research_topics_api.py`

**Interfaces:**
- Consumes: `ResearchTopic`, `ViewpointTopic`, `Analysis.core_takeaway` (Task 1), `accessible_content_filters`, `get_owned_content` (`src/repositories/access.py`), `JobService`.
- Produces:
  - Pydantic models in `src/schemas/research_topics.py`:
    - `ResearchTopicCreate(name, description="", seed_content_id=None, seed_viewpoint_id=None, auto_backfill=True)`
    - `ResearchTopicUpdate(name=None, description=None, sort_order=None, rescan=False)`
    - `ResearchTopicView(id, name, description, sort_order, video_count, viewpoint_count, backfill_running, synthesis_generated_at, created_at, updated_at)`
    - `TopicSynthesisItem(label, text, viewpoint_ids)` & `TopicSynthesisView(items, model, provider, generated_at, is_stale)`
    - `TopicTimelineNode(content_id, source_id, source_name, platform, title, published_at, headline, has_prediction, viewpoint_count, primary_viewpoint_id, topic_viewpoint_ids, all_viewpoint_count, other_topic_ids)`
    - `TopicTimelineResponse(topic, items, next_cursor, available_months, available_sources, synthesis)`
    - `PoolVideoItem(content_id, source_id, source_name, platform, title, published_at, headline, has_prediction, viewpoint_count, topics)` & `PoolVideoPage(items, next_cursor, total_count, unassigned_count)`
  - `ResearchTopicService` with methods: `list_topics`, `create_topic`, `update_topic`, `delete_topic`, `get_timeline`, `list_pool_videos`, `assign_content`, `unassign_content`, `assign_viewpoint`, `unassign_viewpoint`, `enqueue_backfill`.
  - FastAPI routes in `src/api/routes/research_topics.py`:
    - `GET/POST /api/v1/research-topics`
    - `PATCH/DELETE /api/v1/research-topics/{topic_id}`
    - `GET /api/v1/research-topics/{topic_id}/timeline`
    - `POST /api/v1/research-topics/{topic_id}/backfill`
    - `GET /api/v1/pool/videos`
    - `PUT/DELETE /api/v1/contents/{content_id}/research-topics/{topic_id}`
    - `PUT/DELETE /api/v1/viewpoints/{viewpoint_id}/research-topics/{topic_id}`

- [ ] **Step 1: Write failing unit & API tests for Research Topics CRUD, timeline aggregation, pool & tombstones**

Create `tests/test_research_topics.py` and `tests/test_research_topics_api.py`:
- `test_topic_crud_and_delete_preserves_contents_and_viewpoints`: creates topic (duplicate trimmed/casefolded name raises `ConflictError` → `409`), updates name/description, deletes topic → asserts `ViewpointTopic` rows are 0 while `Content` and `Viewpoint` rows remain untouched.
- `test_timeline_aggregates_multi_viewpoint_video_into_one_node_and_falls_back_headline`: creates a video with `core_takeaway=None` and 3 viewpoints (1 `prediction`, 2 `interpretation`), assigns 2 of them to Topic A and 1 to Topic B; asserts `GET /api/v1/research-topics/{A}/timeline` returns exactly 1 node for the video, `viewpoint_count == 2`, `all_viewpoint_count == 3`, `has_prediction == True`, `headline == prediction.topic_label`, `other_topic_ids == [B]`; also verifies `source_id`, `month`, and `only_predictions` filters.
- `test_unassign_writes_user_excluded_tombstone_and_reassign_clears_it`: assigns AI row `(assigned_by="ai", excluded=False)`, calls `DELETE /api/v1/viewpoints/{vp}/research-topics/{t}`, asserts DB row now has `assigned_by="user", excluded=True` and is absent from timeline; calls `PUT` and asserts `assigned_by="user", excluded=False` and reappears.
- `test_pool_videos_filters_unassigned_assigned_and_search`: creates 2 analyzed videos (1 assigned, 1 unassigned); asserts `GET /api/v1/pool/videos?assignment=unassigned` returns only the unassigned video with `total_count=2, unassigned_count=1`, and legacy `GET /api/v1/topics` still returns `200`.

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/Scripts/python.exe -m pytest tests/test_research_topics.py tests/test_research_topics_api.py -v`
Expected: FAIL (`ModuleNotFoundError: No module named 'src.services.research_topics'`).

- [ ] **Step 3: Implement schemas, `ResearchTopicService`, routes, and wiring**

1. Create `src/schemas/research_topics.py` with all request/response Pydantic models and `compute_topic_fingerprint(rows: list[tuple[UUID, datetime]]) -> str`.
2. Create `src/services/research_topics.py`:
   - `ResearchTopicNotFoundError(NotFoundError)` and `ResearchTopicConflictError(ConflictError)`.
   - Headline fallback helper: `analysis.core_takeaway` (if non-empty) → first `prediction` `topic_label` in scope → first `viewpoint` `topic_label` in scope → `content.title`. (Inside a specific topic timeline, prefer a topic-scoped prediction/viewpoint headline when the video spans multiple topics and `core_takeaway` is absent or generic; specifically: if the video has viewpoints outside this topic, use the primary in-topic viewpoint `topic_label`; otherwise prefer `core_takeaway` then primary viewpoint `topic_label` then `content.title`.)
   - `create_topic`: enforces normalized uniqueness, attaches `seed_content_id` or `seed_viewpoint_id` with `assigned_by="user", excluded=False`, and if `auto_backfill=True` enqueues `kind="backfill_topic"` job with idempotency key `backfill_topic:{topic.id}:{uuid4().hex}`.
   - `delete_topic`: explicitly deletes `ViewpointTopic` rows for `topic_id`, cancels queued `backfill_topic` jobs for that topic, then deletes `ResearchTopic`.
   - `get_timeline` & `list_pool_videos`: scope by `accessible_content_filters(principal.user_id)`, filter `ViewpointTopic.excluded.is_(False)`, group by `content_id`, sort by `published_at DESC NULLS LAST, content_id DESC`, compute `available_months` (using configured timezone) and `available_sources`.
3. Create `src/api/routes/research_topics.py`, register `research_topic_service` in `src/bootstrap.py` and `src/api/app.py`, and include router under `/api/v1`.

- [ ] **Step 4: Run tests to verify pass**

Run: `.venv/Scripts/python.exe -m pytest tests/test_research_topics.py tests/test_research_topics_api.py tests/test_viewpoint_api.py -v`
Expected: All PASS.

- [ ] **Step 5: Commit**

```bash
git add src/schemas/research_topics.py src/services/research_topics.py src/api/routes/research_topics.py src/bootstrap.py src/api/app.py tests/test_research_topics.py tests/test_research_topics_api.py
git commit -m "feat: add research topics CRUD, video-aggregated timeline, and viewpoint pool APIs"
```

---

### Task 5: Lightweight LLM Topic Classification, Backfill Jobs & On-Demand Synthesis

**Files:**
- Modify: `src/schemas/research_topics.py`
- Modify: `src/adapters/llm/openai_compatible.py`
- Create: `src/services/topic_ai.py`
- Create: `src/pipeline/topics.py`
- Modify: `src/pipeline/analyze.py`
- Modify: `src/bootstrap.py`
- Modify: `src/api/routes/research_topics.py`
- Modify: `src/services/content_queries.py:58-87` (queue display labels for `classify_topics` / `backfill_topic`)
- Test: `tests/test_topic_ai.py`

**Interfaces:**
- Consumes: `ResearchTopic`, `ViewpointTopic`, `ResearchTopicService`, `compute_topic_fingerprint` (Task 4), `OpenAICompatibleProvider`, `JobService`, `JobProgressTracker`.
- Produces:
  - Protocols `TopicClassificationProvider.classify_topics(request: TopicClassificationRequest) -> TopicClassificationResult` and `TopicSynthesisProvider.synthesize_topic(request: TopicSynthesisRequest) -> TopicSynthesisResult`.
  - `TopicAIService` with `classify_content(principal, content_id)`, `backfill_topic(principal, topic_id, *, progress_callback=None)`, `synthesize_topic(principal, topic_id, *, force=False) -> TopicSynthesisView`.
  - Job handlers `"classify_topics"` (`ClassifyTopicsHandler`) and `"backfill_topic"` (`BackfillTopicHandler`) registered in `src/bootstrap.py`.
  - Endpoint `POST /api/v1/research-topics/{topic_id}/synthesize` (`{ force?: false } -> TopicSynthesisView`).

- [ ] **Step 1: Write failing tests for classification, batch-scoped backfill pruning, tombstone protection, analyze trigger, and synthesis caching/validation**

Create `tests/test_topic_ai.py`:
- `test_analyze_enqueues_classify_topics_only_when_topics_exist_and_failure_is_isolated`: runs `AnalyzeHandler` when user has 0 topics (no `classify_topics` job); creates 1 topic and runs `AnalyzeHandler` again (enqueues 1 `classify_topics` job); simulates LLM failure in `ClassifyTopicsHandler` and asserts content + viewpoints remain intact and accessible.
- `test_backfill_prunes_stale_ai_links_per_batch_and_never_overrides_user_tombstone`: seeds 3 viewpoints: `vp1` (`assigned_by="ai", excluded=False` — stale, provider does NOT return it), `vp2` (`assigned_by="user", excluded=True` — provider DOES return it), `vp3` (unassigned — provider DOES return it), plus `vp4` (`assigned_by="user", excluded=False` — provider does NOT return it). Runs `backfill_topic` and asserts: `vp1` removed, `vp2` stays `excluded=True`, `vp3` added as `assigned_by="ai"`, `vp4` kept as `assigned_by="user"`.
- `test_classify_rejects_unknown_ids_from_llm`: fake provider returns an unknown `topic_id` or `viewpoint_id`; asserts `AnalysisValidationError` / `DomainValidationError` is raised and nothing is partially committed for that batch.
- `test_synthesize_caches_by_fingerprint_validates_citations_and_recomputes_on_force`: calls `POST /api/v1/research-topics/{id}/synthesize` twice → fake provider called once; adds a new viewpoint to the topic → fingerprint changes → provider called again; fake provider returning a `viewpoint_id` outside the topic raises `422` validation error.

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/Scripts/python.exe -m pytest tests/test_topic_ai.py -v`
Expected: FAIL (`ModuleNotFoundError: No module named 'src.services.topic_ai'`).

- [ ] **Step 3: Implement provider methods, `TopicAIService`, pipeline handlers, and synthesize route**

1. Add classification & synthesis request/result Pydantic models and Protocols to `src/schemas/research_topics.py`.
2. Add `TOPIC_CLASSIFICATION_PROMPT`, `TOPIC_SYNTHESIS_PROMPT`, `classify_topics()`, and `synthesize_topic()` to `OpenAICompatibleProvider` in `src/adapters/llm/openai_compatible.py` (strict JSON object, explicit instruction not to force cross-author consensus or give investment advice).
3. Create `src/services/topic_ai.py` (`BATCH_SIZE = 30`):
   - `classify_content`: loads user topics + content's viewpoints; skips if either is empty; batches by 30; validates all returned IDs belong to the batch/topic set; reconciles per batch keeping every `assigned_by="user"` row untouched.
   - `backfill_topic`: loads target topic + all accessible viewpoints for the user; iterates in batches of 30 with progress callback (`processed / total`); for each batch, deletes only `ViewpointTopic` rows where `topic_id == target`, `viewpoint_id IN batch_ids`, `assigned_by == "ai"`, `excluded == False`, and `viewpoint_id NOT IN matched_ids`, and inserts `assigned_by="ai", excluded=False` for matched IDs that do not already have a row (skipping any `excluded=True` or `assigned_by="user"` row).
   - `synthesize_topic`: loads active viewpoints for topic (capped at latest 60), computes fingerprint; returns cached `TopicSynthesisView` if fingerprint matches and `not force`; otherwise calls provider, validates every item's `viewpoint_ids` is non-empty and subset of topic's viewpoint IDs, persists `synthesis_summary`, `synthesis_fingerprint`, `synthesis_generated_at`.
4. Create `src/pipeline/topics.py` (`ClassifyTopicsHandler`, `BackfillTopicHandler`), update `AnalyzeHandler` in `src/pipeline/analyze.py` to enqueue `classify_topics` when user has ≥ 1 `ResearchTopic`, register both handlers in `src/bootstrap.py`, add stage labels in `src/services/content_queries.py`, and add `POST /api/v1/research-topics/{topic_id}/synthesize` to `src/api/routes/research_topics.py`.

- [ ] **Step 4: Run tests to verify pass**

Run: `.venv/Scripts/python.exe -m pytest tests/test_topic_ai.py tests/test_research_topics_api.py tests/e2e/test_pipeline.py -v`
Expected: All PASS.

- [ ] **Step 5: Commit**

```bash
git add src/schemas/research_topics.py src/adapters/llm/openai_compatible.py src/services/topic_ai.py src/pipeline/topics.py src/pipeline/analyze.py src/bootstrap.py src/api/routes/research_topics.py src/services/content_queries.py tests/test_topic_ai.py
git commit -m "feat: add decoupled LLM topic classification, backfill jobs, and on-demand synthesis"
```

---

### Task 6: Frontend API Client, Types, Routing & Dual-Workspace Shell

**Files:**
- Modify: `web/src/api/types.ts`
- Modify: `web/src/api/client.ts`
- Modify: `web/src/routes.ts`
- Modify: `web/src/App.tsx`
- Modify: `web/src/pages/WorkspacePage.tsx`
- Modify: `web/src/components/JobCenter.tsx` (add `classify_topics` & `backfill_topic` labels)
- Test: `web/src/api/client.test.ts`

**Interfaces:**
- Consumes: All backend endpoints from Tasks 3–5.
- Produces:
  - TS types: `ResearchTopic`, `TopicTimelineNode`, `TopicTimelineResponse`, `TopicSynthesis`, `PoolVideoItem`, `PoolVideoPage`, updated `Viewpoint.topic_ids`, `Content.core_takeaway`, `Content.topic_ids`, `Content.active_job_stage`, `Content.active_job_progress`.
  - `apiClient` methods: `listResearchTopics`, `createResearchTopic`, `updateResearchTopic`, `deleteResearchTopic`, `backfillResearchTopic`, `getResearchTopicTimeline`, `synthesizeResearchTopic`, `listPoolVideos`, `assignContentTopic`, `unassignContentTopic`, `assignViewpointTopic`, `unassignViewpointTopic`.
  - Route helpers in `web/src/routes.ts`: `topicsPath(topicId?: string, contentId?: string)`, `bloggersPath(sourceId?: string, contentId?: string)`.

- [ ] **Step 1: Write failing client and routing tests**

In `web/src/api/client.test.ts`:
- Add tests asserting `apiClient.listResearchTopics()`, `createResearchTopic()`, `getResearchTopicTimeline()`, `synthesizeResearchTopic()`, `listPoolVideos()`, and `assignContentTopic()`/`unassignViewpointTopic()` send expected paths, query params, and HTTP methods.

- [ ] **Step 2: Run frontend tests to verify failure**

Run: `cd web && npm test -- --run src/api/client.test.ts`
Expected: FAIL (`apiClient.listResearchTopics is not a function`).

- [ ] **Step 3: Implement TS types, API client methods, routes, and topbar shell**

1. Update `web/src/api/types.ts` (add new research-topic & pool interfaces, extend `Viewpoint` and `Content`, remove unused `Brief` usage).
2. Update `web/src/api/client.ts` with all new endpoints; remove `getBrief` / `refreshBrief`.
3. Update `web/src/routes.ts` & `web/src/App.tsx`:
   - Routes: `/` → `<Navigate to="/topics" replace />`, `/topics`, `/topics/pool`, `/topics/:topicId`, `/bloggers`, `/bloggers/:sourceId`, plus legacy redirects `/timeline/all*` → `/topics` and `/timeline/sources/:sourceId*` → `/bloggers/:sourceId`.
4. Add `classify_topics` ("正在归类议题" / "等待归类议题" / "议题归类失败") and `backfill_topic` ("正在回扫历史观点" / "等待回扫历史" / "历史回扫失败") to `web/src/components/JobCenter.tsx`.

- [ ] **Step 4: Run test to verify pass**

Run: `cd web && npm test -- --run src/api/client.test.ts src/components/JobCenter.test.tsx`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add web/src/api/types.ts web/src/api/client.ts web/src/routes.ts web/src/App.tsx web/src/components/JobCenter.tsx web/src/api/client.test.ts
git commit -m "feat(web): add research topics API client, routes, and job stage labels"
```

---

### Task 7: 「议题研究」Frontend — Topic Rail, Form 1 Compact Timeline, Viewpoint Pool & Dialogs

**Files:**
- Create: `web/src/components/ResearchTopicRail.tsx`
- Create: `web/src/components/TopicTimelineView.tsx`
- Create: `web/src/components/ViewpointPoolView.tsx`
- Create: `web/src/components/TopicDialogs.tsx`
- Create: `web/src/hooks/useResearchTopics.ts`
- Test: `web/src/components/TopicWorkspace.test.tsx`

**Interfaces:**
- Consumes: `apiClient` methods and types from Task 6; `useDialogAccessibility`.
- Produces:
  - `ResearchTopicRail({ topics, activeTopicId, totalPoolVideos, unassignedPoolVideos, onSelect, onCreate, onEdit, onDelete })`
  - `TopicTimelineView({ topicId, selectedContentId, onSelectContent, onOpenPool, onAssignContent })`
  - `ViewpointPoolView({ selectedContentId, topics, onSelectContent, onAssignContent, onCreateTopic })`
  - `CreateEditTopicDialog` & `AssignTopicDialog` in `web/src/components/TopicDialogs.tsx`.

- [ ] **Step 1: Write failing component tests for Topic Rail, Form 1 Compact Timeline, Pool, and Dialogs**

Create `web/src/components/TopicWorkspace.test.tsx`:
- `renders compact vertical timeline grouped by month and date with one node per video`: verifies month divider, date label, headline, blogger name, viewpoint count badge, switching `时间轴` ↔ `按博主`, filtering by `仅看含研判`, and clicking `AI 梳理演变` to render cited items.
- `creates and deletes research topics from the rail without dropping pool items`: opens create dialog, submits name/description, verifies `createResearchTopic` call; deletes topic with confirmation and verifies `deleteResearchTopic` call.
- `filters viewpoint pool by unassigned and opens assign dialog to link or seed new topic`: switches pool filter to `未归议题`, clicks `+ 归入`, toggles a topic checkbox and triggers `以此新建议题`.

- [ ] **Step 2: Run test to verify it fails**

Run: `cd web && npm test -- --run src/components/TopicWorkspace.test.tsx`
Expected: FAIL (components do not exist yet).

- [ ] **Step 3: Implement the 4 components and hook matching the approved v2 prototype**

Implement `useResearchTopics.ts`, `ResearchTopicRail.tsx`, `TopicTimelineView.tsx` (Form 1 compact vertical spine with month dividers, date column, vertical rail + blogger color dot, 2-line compact video node, `时间轴 / 按博主` switcher, month/blogger/`仅看含研判` filters, on-demand `✦ AI 梳理演变` banner with clickable citation links that open the cited content/viewpoint), `ViewpointPoolView.tsx` (search, `全部 / 未归议题 / 已归议题` chips, compact video rows, `+ 归入`), and `TopicDialogs.tsx` (`CreateEditTopicDialog` with optional `rescan` checkbox on edit + `AssignTopicDialog` supporting both content-level and single-viewpoint assignment + `+ 以此新建议题`).

- [ ] **Step 4: Run tests to verify pass**

Run: `cd web && npm test -- --run src/components/TopicWorkspace.test.tsx`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add web/src/hooks/useResearchTopics.ts web/src/components/ResearchTopicRail.tsx web/src/components/TopicTimelineView.tsx web/src/components/ViewpointPoolView.tsx web/src/components/TopicDialogs.tsx web/src/components/TopicWorkspace.test.tsx
git commit -m "feat(web): add research topic rail, compact vertical timeline, pool, and dialogs"
```

---

### Task 8: 「博主池」Standalone Page, Enhanced `ContentDetail`, Workspace Wiring, Cleanup & Full Verification

**Files:**
- Create: `web/src/components/BloggerPoolView.tsx`
- Modify: `web/src/components/ContentDetail.tsx`
- Modify: `web/src/components/ViewpointList.tsx`
- Modify: `web/src/pages/WorkspacePage.tsx`
- Modify: `web/src/styles.css`
- Delete: `web/src/components/DailyBrief.tsx`, `web/src/components/DailyBrief.test.tsx`, `web/src/hooks/useBrief.ts`, `web/src/components/TopicExplorer.tsx`, `web/src/components/TopicExplorer.test.tsx`, `web/src/components/BloggerTimeline.tsx`, `web/src/components/BloggerTimeline.test.tsx`
- Modify: `web/src/App.test.tsx`, `web/src/components/ContentDetail.test.tsx`
- Create: `web/src/components/BloggerPoolView.test.tsx`

**Interfaces:**
- Consumes: Task 6 routes/client, Task 7 topic workspace components & dialogs, existing `SourceManager`, `HistoryRangeDialog`, `ImportDialog`, `JobCenter`, `SetupPanel`.
- Produces: Complete dual-workspace `WorkspacePage` (`议题研究` default + `博主池` standalone), context-aware `ContentDetail` drawer/pane, and passing full-stack regression suite.

- [ ] **Step 1: Write failing tests for Blogger Pool, context-aware `ContentDetail`, and dual-workspace `App`**

1. Create `web/src/components/BloggerPoolView.test.tsx`: verifies compact video cards show `core_takeaway`, live processing badge (`● 正在转录 64%`) when `active_job_stage` is present, topic tags, `+ 归入` button, and `按时间选段分析历史` trigger; verifies zero `/comparison` requests are fired.
2. Update `web/src/components/ContentDetail.test.tsx`: verifies when `contextTopicId` is passed, viewpoints in that topic appear under "本议题相关论点" ahead of "本期视频其他论点", per-viewpoint topic assignment button works, and reanalysis confirmation mentions manual topic assignments.
3. Update `web/src/App.test.tsx`: verifies `/` lands on「议题研究」with zero `DailyBrief` and zero `/briefs/` requests, topbar switches cleanly between「议题研究」and「博主池」, topbar has no `API 文档` link or duplicate `添加来源` button, and `/timeline/all` redirects to `/topics`.

- [ ] **Step 2: Run tests to verify failure**

Run: `cd web && npm test -- --run src/components/BloggerPoolView.test.tsx src/components/ContentDetail.test.tsx src/App.test.tsx`
Expected: FAIL.

- [ ] **Step 3: Implement `BloggerPoolView`, update `ContentDetail` / `ViewpointList` / `WorkspacePage` / `styles.css`, and delete retired components**

1. Create `web/src/components/BloggerPoolView.tsx` (blogger header + `按时间选段分析历史` + compact video cards showing `core_takeaway` or live `active_job_stage` + `active_job_progress`, topic tags, `+ 归入`).
2. Update `web/src/components/ContentDetail.tsx` and `web/src/components/ViewpointList.tsx`:
   - Accept optional `contextTopicId`, `contextTopicName`, `topics`, `onAssignViewpointTopic`.
   - Partition viewpoints into in-topic section first and other-viewpoints section second when opened from a topic.
   - Remove legacy inline per-prediction `Comparison` auto-fetch from `ViewpointList.tsx`.
   - Update reanalysis confirmation copy to warn that manual viewpoint edits and manual topic assignments will be replaced.
3. Refactor `web/src/pages/WorkspacePage.tsx`:
   - Clean topbar: brand + `议题研究 | 博主池` mode switch + `导入内容` + `任务中心` + `设置`.
   - When in `/topics*`: left rail = `ResearchTopicRail`, center = `ViewpointPoolView` or `TopicTimelineView`, right = `ContentDetail` or `JobCenter`.
   - When in `/bloggers*`: left rail = `SourceSidebar` (without `全部更新` pseudo-row; plus `+ 关注 / 管理博主`), center = `BloggerPoolView`, right = `ContentDetail` or `JobCenter`.
   - On `jobs-settled` event, refresh topics, timeline/pool, and contents (no brief sync).
4. Add compact timeline spine, mode tabs, topic rail, and narrow-screen slide-over drawer styles to `web/src/styles.css` using the existing warm paper CSS variables (`--paper`, `--canvas`, `--accent`, `--border`, `--muted`).
5. Delete retired files: `DailyBrief.tsx`, `DailyBrief.test.tsx`, `useBrief.ts`, `TopicExplorer.tsx`, `TopicExplorer.test.tsx`, `BloggerTimeline.tsx`, `BloggerTimeline.test.tsx`.

- [ ] **Step 4: Run full verification suite (backend unit + E2E + frontend tests + typecheck & build)**

Run:
```bash
.venv/Scripts/python.exe -m pytest tests/ --ignore=tests/e2e -q
.venv/Scripts/python.exe -m pytest tests/e2e/test_pipeline.py tests/e2e/test_recovery.py -q
cd web && npm test -- --run && npm run build
```
Expected: All backend unit tests, E2E tests, frontend Vitest tests, `tsc --noEmit`, and `vite build` pass with 0 errors.

- [ ] **Step 5: Commit**

```bash
git add -A
git commit -m "feat(web): ship dual-workspace topic timeline, blogger pool, and remove daily brief"
```
