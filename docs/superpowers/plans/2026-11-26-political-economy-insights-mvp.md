# Political Economy Insights MVP Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a local, source-traceable political/economic research tool that ingests one year of YouTube/Bilibili subscriptions plus WeChat articles, transcribes and analyzes them, and presents the approved daily-brief/three-pane/blogger-timeline experience.

**Architecture:** A modular Python/FastAPI backend owns tenant-scoped persistence, source adapters, a durable database job queue, dual ASR providers, structured LLM analysis, and read APIs. An independent React/TypeScript/Vite frontend implements the approved Folo-inspired interaction without copying Folo business code; the local app starts API, worker, and scheduler together but retains separate-worker deployment boundaries.

**Tech Stack:** Python 3.11+ (current host 3.14.6), FastAPI, Pydantic 2, SQLAlchemy 2, Alembic, SQLite/PostgreSQL-compatible SQL, yt-dlp, trafilatura, OpenAI-compatible APIs, existing FunASR GGUF CLI, React, TypeScript, Vite, npm, pytest, Vitest, Testing Library, Playwright.

**Spec:** `docs/superpowers/specs/2026-11-26-political-economy-insights-design.md`

## Global Constraints

- Read the spec and this plan before each task; the approved UI is `.superpowers/brainstorm/2029-1795664297/content/homepage-combined-v2.html`.
- Initial YouTube/Bilibili discovery processes every downloadable video published at or after `subscribed_at - 365 days`; no item-count or duration cap.
- Implement both `LocalFunASRProvider` and `OpenAIASRProvider`; every successful video transcript must contain real segment timestamps.
- AI viewpoints require source URLs and valid transcript-segment or article-paragraph evidence; missing source fields remain `null`.
- Viewpoint edits overwrite the current row, set `edited_by_user=true`, and create no AI-output or edit-history table; original content and source links remain intact.
- V1 is single-user local mode on `127.0.0.1`, but every user-owned query accepts a `Principal`; private imports must already pass two-user isolation tests.
- Store datetimes as timezone-aware UTC; brief dates and schedules use configured timezone, default `Asia/Shanghai`; brief inclusion uses original publication date.
- API prefix is `/api/v1`; list page size defaults to 50; local ASR concurrency is 1; scheduled source sync is 07:00 local time.
- Jobs run initially plus at most three automatic retries, with 1/5/15-minute backoff; an expired worker lease is recoverable and active jobs heartbeat.
- Use npm because pnpm is absent. Declare every new backend/frontend dependency explicitly; do not copy Folo source or `icons/mgc` assets.
- Never print or commit real keys, cookies, `.env`, databases, or downloaded private media. `.env.example` must contain placeholders only.
- The root is currently not a Git repository. Do not initialize Git or create commits without user approval; commit steps below apply only after that approval and the required worktree setup.
- External platforms and paid APIs are mocked in automated tests. The final task also runs the real-source acceptance path without substituting import-only checks for real calls.

## Review Focus

- Mixed channel discovery results: upcoming/live/private/non-video entries must not block or fabricate work; pinned by `test_discovery_skips_unavailable_without_blocking` in Task 3.
- Public versus private content: local HTML/text must never leak across users; pinned by `test_private_import_cannot_be_read_by_other_user` in Tasks 4 and 8.
- Long transcripts and articles: chunking must preserve stable evidence IDs and avoid silent truncation; pinned by `test_long_input_chunks_preserve_evidence_ids` in Task 6.
- Worker crash and long ASR execution: heartbeat and lease recovery must prevent concurrent duplicate completion; pinned by `test_expired_lease_is_recovered_once` in Task 2.
- Backfill and edits around midnight: old content must not enter today's brief and edits must invalidate the publication-day brief; pinned by both brief tests in Task 9.

---

### Task 1: Tenant-Aware Persistence and Local Configuration

**Files:**
- Modify: `requirements.txt`, `.env.example`, `src/config.py`
- Create: `requirements-dev.txt`, `pytest.ini`, `.gitignore`
- Create: `src/db/base.py`, `src/db/session.py`, `src/db/models.py`
- Create: `src/api/deps.py`, `src/schemas/auth.py`
- Create: `alembic.ini`, `alembic/env.py`, `alembic/versions/20261126_01_initial.py`
- Test: `tests/conftest.py`, `tests/test_foundation.py`, `tests/test_migrations.py`

**Interfaces:**
- Consumes: Existing OpenAI/ASR environment variables and existing local FunASR paths.
- Produces: `Settings` via `get_settings()`, `SessionLocal`, `get_session()`, `Principal(user_id: UUID, display_name: str)`, `get_current_principal()`, and SQLAlchemy models named `User`, `Source`, `Subscription`, `Content`, `LibraryItem`, `MediaAsset`, `Transcript`, `TranscriptSegment`, `Analysis`, `Viewpoint`, `Evidence`, `Job`, `DailyBrief`. `Source` also has owner/visibility fields and `LibraryItem` has `(user_id, content_id, added_at, read_at)`.

- [ ] **Step 1: Declare dependencies and write the failing configuration/model tests**

Add the spec's FastAPI/SQLAlchemy/Alembic/HTTP/article-extraction dependencies to `requirements.txt`; add pytest, pytest-asyncio, httpx test support and Playwright to `requirements-dev.txt`. Tests must assert a stable local principal, timezone-aware timestamps, UUID IDs, unique public `(platform, external_id)`, unique private `(owner_user_id, content_hash)`, and absence of any viewpoint-version model.

```python
def test_local_principal_is_stable(principal_factory):
    first = principal_factory()
    second = principal_factory()
    assert first.user_id == second.user_id
    assert first.display_name == "Local User"
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `python -m pytest tests/test_foundation.py tests/test_migrations.py -v`  
Expected: FAIL because the database modules, settings and migration do not exist.

- [ ] **Step 3: Implement settings, models, migration and local authentication boundary**

Use `pydantic-settings`; default database is `sqlite:///data/insights.db`, host `127.0.0.1`, port `8765`, timezone `Asia/Shanghai`, ASR provider `local`, local ASR concurrency `1`, chunk size `24000`. Model all fields in spec section 6, including `Content.visibility`, nullable `owner_user_id`, `published_at_estimated`, `Viewpoint.topic_key/topic_label/edited_by_user`, job lease/idempotency fields and brief staleness. Use SQLAlchemy generic `Uuid`, `JSON` and timezone-aware `DateTime`, not SQLite-only types. Seed only the local user in local mode.

- [ ] **Step 4: Harden local files and verify migration**

`.gitignore` must include `.env`, cookie files, `data/`, `.superpowers/`, Python/Node build artifacts. Replace the suspicious `.env.example` value with `OPENAI_API_KEY=your-api-key-here`; never copy the old value into any file or log. Run `alembic upgrade head` against a temporary database and assert all expected tables exist while `data/app.db` is untouched.

- [ ] **Step 5: Run the tests to verify they pass**

Run: `python -m pytest tests/test_foundation.py tests/test_migrations.py -v`  
Expected: PASS; migration upgrade/downgrade/upgrade succeeds on a temporary database.

- [ ] **Step 6: Commit after Git use is approved**

```bash
git add requirements.txt requirements-dev.txt pytest.ini .gitignore .env.example src/config.py src/db src/api/deps.py src/schemas/auth.py alembic.ini alembic tests
git commit -m "feat: add tenant-aware application foundation"
```

### Task 2: Durable Job Queue, Worker and Scheduler

**Files:**
- Create: `src/jobs/service.py`, `src/jobs/worker.py`, `src/jobs/scheduler.py`, `src/jobs/types.py`
- Test: `tests/test_jobs.py`

**Interfaces:**
- Consumes: Task 1 `Job`, `SessionLocal`, `Principal` and settings.
- Produces: `JobService.enqueue(...) -> Job`, `claim(worker_id, now, kinds=None) -> Job | None`, `heartbeat(job_id, worker_id, now) -> None`, `succeed(job_id, worker_id) -> None`, `fail(job_id, worker_id, error, now) -> Job`; `Worker.run_once(handlers) -> bool`; `Scheduler.enqueue_due(now) -> list[Job]`.

- [ ] **Step 1: Write failing tests for idempotency, backoff and crash recovery**

```python
def test_expired_lease_is_recovered_once(job_service, expired_job, frozen_now):
    first = job_service.claim(uuid4(), frozen_now)
    second = job_service.claim(uuid4(), frozen_now)
    assert first.id == expired_job.id
    assert second is None

def test_retry_schedule(job_service, failed_job_factory):
    job = failed_job_factory(attempt=1)
    assert job.run_after == job.last_failed_at + timedelta(minutes=1)
```

Also assert duplicate idempotency keys return the same job and the fourth failure is terminal `failed` with a manual retry path.

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_jobs.py -v`  
Expected: FAIL with missing `src.jobs.service`.

- [ ] **Step 3: Implement atomic claims, heartbeat and retry state transitions**

`enqueue` takes `principal`, `kind`, `idempotency_key`, optional `content_id/subscription_id`, payload and `run_after`. Claim with an optimistic conditional update and inspect affected row count so SQLite and PostgreSQL both avoid double claims. Leases last five minutes; worker heartbeats every 60 seconds during blocking handlers. Store sanitized errors and reset terminal failure to queued on manual retry without creating a duplicate job.

- [ ] **Step 4: Implement worker registry and daily scheduler**

`JobHandler` is `Callable[[Job], None]`; unknown kinds return a retryable configuration error. `Scheduler.enqueue_due` creates one discovery job per enabled subscription for the local 07:00 occurrence and one per manual sync request, using date/source-specific idempotency keys.

- [ ] **Step 5: Run tests to verify they pass**

Run: `python -m pytest tests/test_jobs.py -v`  
Expected: PASS, including no duplicate claim and 1/5/15-minute backoff.

- [ ] **Step 6: Commit after Git use is approved**

```bash
git add src/jobs tests/test_jobs.py
git commit -m "feat: add durable processing job queue"
```

### Task 3: YouTube/Bilibili Sources and 365-Day Discovery

**Files:**
- Create: `src/adapters/sources/base.py`, `src/adapters/sources/ytdlp.py`, `src/adapters/sources/registry.py`
- Create: `src/services/sources.py`, `src/schemas/sources.py`
- Create: `src/api/app.py`, `src/api/routes/sources.py`, `src/api/routes/videos.py`
- Modify: `src/crawler/downloader.py` to become a compatibility wrapper or leave it unused without new callers.
- Test: `tests/test_sources.py`, `tests/test_source_api.py`

**Interfaces:**
- Consumes: Task 1 models/principal and Task 2 `JobService`.
- Produces: `SourceAdapter.profile(url)`, `discover(source, since, cursor=None)`, `download(content, destination)`; `DiscoveryPage(items, next_cursor)`; `SourceService.subscribe(principal, url, group_name="默认")`, `import_video(principal, url) -> Content`, `discover_subscription(subscription_id, now)`; `create_app()`.

- [ ] **Step 1: Write failing discovery, single-video and API tests**

Fix `now` and include entries at exactly `now - 365 days`, one second older, Shorts, ended replays, an in-progress live video and an unavailable item. Assert all downloadable in-range items receive download jobs, older items do not, and discovery pages continue until exhausted. Separately assert a single YouTube/Bilibili URL creates one user `LibraryItem` and download job without triggering channel backfill.

```python
def test_discovery_skips_unavailable_without_blocking(discover_mixed_channel, now):
    result = discover_mixed_channel(now=now)
    assert {item.external_id for item in result.processable} == {"normal", "short", "replay"}
    assert result.unavailable["upcoming"] == "upcoming"
    assert len(result.download_jobs) == 3
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_sources.py tests/test_source_api.py -v`  
Expected: FAIL because source adapters and routes do not exist.

- [ ] **Step 3: Implement source URL recognition and yt-dlp metadata discovery**

Provide separate registry entries for YouTube and Bilibili backed by focused yt-dlp adapter classes. Canonicalize URLs without stripping required video/channel IDs. Use playlist pagination/flat metadata where it contains reliable publication and live-status fields; fetch detailed metadata only when needed for the cutoff. Do not use the old `max_videos_per_channel` limit. Record unavailable metadata with `availability` and no fake transcript job. Single-video import resolves metadata directly and never invokes profile/discovery.

- [ ] **Step 4: Implement subscriptions, library membership, discovery handler and API**

Routes: `POST /api/v1/sources`, `GET /api/v1/sources`, `PATCH /api/v1/subscriptions/{id}`, `POST /api/v1/subscriptions/{id}/sync`, `POST /api/v1/imports/video`. Subscribing creates source/subscription and the initial discovery job; discovery creates a `LibraryItem` for the subscription owner even when public content already exists. Incremental sync uses stored cursor plus platform external-ID/URL deduplication. Include per-source unread counts derived from `LibraryItem.read_at` and processing errors in list responses.

- [ ] **Step 5: Run tests to verify they pass**

Run: `python -m pytest tests/test_sources.py tests/test_source_api.py -v`  
Expected: PASS with no artificial count/duration limit and no duplicate jobs on repeated discovery.

- [ ] **Step 6: Commit after Git use is approved**

```bash
git add src/adapters/sources src/services/sources.py src/schemas/sources.py src/api src/crawler/downloader.py tests/test_sources.py tests/test_source_api.py
git commit -m "feat: add video subscriptions and yearly backfill"
```

### Task 4: WeChat and Private Local Article Import

**Files:**
- Create: `src/adapters/articles/base.py`, `src/adapters/articles/wechat.py`
- Create: `src/services/imports.py`, `src/schemas/imports.py`, `src/api/routes/imports.py`
- Modify: `src/api/app.py`
- Test: `tests/test_article_imports.py`, `tests/test_content_isolation.py`

**Interfaces:**
- Consumes: Tasks 1–3 content/source models, principal and `JobService`.
- Produces: `ArticleExtractor.extract(url) -> ArticleDocument`; `ImportService.import_wechat(principal, url)`, `import_local(principal, filename, text, source_name, source_url=None, published_at=None) -> Content`; `ArticleDocument.paragraphs: list[str]`.

- [ ] **Step 1: Write failing extraction, paragraph and privacy tests**

Use saved WeChat-like HTML fixtures with script/style/noise, a blocked response, and two principals importing identical private text. Assert clean nonempty paragraphs, public URL import versus private local import, per-user private deduplication and automatic analyze jobs.

```python
def test_private_import_cannot_be_read_by_other_user(import_service, user_a, user_b):
    content = import_service.import_local(user_a, "note.txt", "第一段\n第二段", "个人材料")
    assert content.visibility == "private"
    assert import_service.get_for_principal(user_b, content.id) is None
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_article_imports.py tests/test_content_isolation.py -v`  
Expected: FAIL because import services do not exist.

- [ ] **Step 3: Implement extraction and user-scoped imports**

Use HTTP timeouts and trafilatura plus explicit paragraph preservation; never execute webpage scripts. Reject empty extraction and access-denied pages with actionable errors. Local HTML is converted to plain text paragraphs and stored privately under an owner-scoped private `Source`; no raw HTML is sent to the frontend. Public URL content deduplicates globally, private files by `(owner_user_id, content_hash)`. Every successful import creates the current user's `LibraryItem`, including when another user already imported the same public content.

- [ ] **Step 4: Add import endpoints**

Routes: `POST /api/v1/imports/wechat` accepting one or many URLs and `POST /api/v1/imports/local` accepting multipart HTML/text. Return one result per input so a failed URL does not discard successful batch items.

- [ ] **Step 5: Run tests to verify they pass**

Run: `python -m pytest tests/test_article_imports.py tests/test_content_isolation.py -v`  
Expected: PASS, including two-user isolation and partial batch failure.

- [ ] **Step 6: Commit after Git use is approved**

```bash
git add src/adapters/articles src/services/imports.py src/schemas/imports.py src/api tests/test_article_imports.py tests/test_content_isolation.py
git commit -m "feat: import public and private articles safely"
```

### Task 5: Media Download and Dual Timestamped ASR

**Files:**
- Create: `src/adapters/asr/base.py`, `src/adapters/asr/local_funasr.py`, `src/adapters/asr/openai_asr.py`, `src/adapters/asr/registry.py`
- Create: `src/adapters/storage/base.py`, `src/adapters/storage/local.py`
- Create: `src/services/media.py`, `src/services/transcripts.py`
- Create: `src/pipeline/download.py`, `src/pipeline/transcribe.py`
- Test: `tests/test_asr_providers.py`, `tests/test_transcription_pipeline.py`, `tests/fixtures/sample.srt`

**Interfaces:**
- Consumes: Task 3 `SourceAdapter.download`, Task 1 media/transcript models, Task 2 worker handlers.
- Produces: `TranscriptSegmentInput(index, start_ms, end_ms, text)`, `TranscriptResult(text, segments, provider, model, language)`, `ASRProvider.transcribe(audio_path: Path, *, language: str | None = None) -> TranscriptResult`, `AudioExtractor.extract(input_path, output_path)`, `MediaStore.put/open/delete` with a content-addressed `LocalMediaStore`, `TranscriptionService.transcribe_content(content_id, provider_name=None)`. All media handlers depend on `MediaStore`, not direct global paths.

- [ ] **Step 1: Write failing SRT, cloud-response and cleanup tests**

Test multi-line SRT, malformed timings, nonzero CLI exit, OpenAI-compatible segments, missing timestamps, unsupported audio conversion and successful artifact cleanup. No provider may invent a single full-duration segment when timestamps are absent.

```python
def test_cloud_asr_rejects_missing_timestamps(fake_client):
    provider = OpenAIASRProvider(fake_client, model="whisper-1")
    with pytest.raises(TimestampUnavailableError):
        provider.transcribe(Path("audio.m4a"), language="zh")
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_asr_providers.py tests/test_transcription_pipeline.py -v`  
Expected: FAIL because provider modules do not exist.

- [ ] **Step 3: Implement local FunASR and WAV extraction**

Inject a subprocess runner for tests. Production invokes the existing CLI without `shell=True`: `asr/runtime/llama-funasr-cli.exe --enc asr/gguf/funasr-encoder-f16.gguf -m asr/gguf/qwen3-0.6b-q8_0.gguf --vad asr/gguf/fsmn-vad.gguf -a <wav> --srt`; decode UTF-8 explicitly and parse stdout SRT. Invoke `asr/tools/Extract-Audio.ps1 -InputPath <in> -OutputPath <out>` for unsupported input and validate nonempty WAV output.

- [ ] **Step 4: Implement cloud ASR and pipeline handlers**

Request `response_format="verbose_json"` and `timestamp_granularities=["segment"]`; map provider segment seconds to integer milliseconds. Download stores content-addressed local media and hashes; transcribe persists segments atomically, enqueues analyze, and cleans temporary WAV/audio according to settings without deleting evidence text.

- [ ] **Step 5: Run tests to verify they pass**

Run: `python -m pytest tests/test_asr_providers.py tests/test_transcription_pipeline.py -v`  
Expected: PASS for both providers and all failure paths.

- [ ] **Step 6: Commit after Git use is approved**

```bash
git add src/adapters/asr src/services/media.py src/services/transcripts.py src/pipeline tests/test_asr_providers.py tests/test_transcription_pipeline.py tests/fixtures/sample.srt
git commit -m "feat: add local and cloud timestamped transcription"
```

### Task 6: Chunked Structured Analysis with Verifiable Evidence

**Files:**
- Create: `src/adapters/llm/base.py`, `src/adapters/llm/openai_compatible.py`
- Create: `src/schemas/analysis.py`, `src/services/analysis.py`, `src/services/brief_state.py`
- Create: `src/pipeline/analyze.py`
- Modify: `src/pipeline/engine.py` to contain only a compatibility composition root or no longer be imported.
- Test: `tests/test_analysis_schema.py`, `tests/test_analysis_service.py`

**Interfaces:**
- Consumes: Task 4 article paragraphs, Task 5 transcript segments, Task 1 analysis/viewpoint/evidence models.
- Produces: `AnalysisRequest`, `AnalysisResult`, `ViewpointInput`, `EvidenceInput`, `EvidenceItem(evidence_id: str, text: str)`, `EvidenceDocument(items: list[EvidenceItem])`, `EvidenceChunk(items: list[EvidenceItem])`, `chunk_document(document, max_chars=24000)`, `AnalysisProvider.analyze(request)`, `AnalysisService.analyze_content(principal, content_id, force=False)`, `invalidate_for_content(session, user_id, content_id)`. Evidence IDs are stable `segment:{index}` or `paragraph:{index}` strings.

- [ ] **Step 1: Write failing validation and long-input tests**

Cover invalid JSON, an invented quote, out-of-range segment/paragraph IDs, missing prediction fields becoming `null`, zero viewpoints, and input larger than 24,000 characters. Assert every chunk retains original segment/paragraph IDs and no tail content is dropped.

```python
def test_long_input_chunks_preserve_evidence_ids(long_document):
    chunks = chunk_document(long_document, max_chars=24000)
    assert [item.evidence_id for chunk in chunks for item in chunk.items] == [
        item.evidence_id for item in long_document.items
    ]
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_analysis_schema.py tests/test_analysis_service.py -v`  
Expected: FAIL because analysis schemas/services do not exist.

- [ ] **Step 3: Implement schemas, chunking and OpenAI-compatible provider**

`ViewpointInput` contains `type`, `topic_label`, `statement`, `rationale`, `subject`, `direction`, `time_range_start`, `time_range_end`, `conditions`, `uncertainty`, `position`, and evidence. Evidence references stable segment/paragraph IDs plus a quote. Request JSON object output and validate with Pydantic; do not persist raw responses. Chunk at whole segment/paragraph boundaries with per-part title/author context, concatenate part summaries, and merge viewpoints using exact normalized topic/statement/evidence deduplication.

- [ ] **Step 4: Implement evidence validation and atomic current-analysis replacement**

Normalize whitespace only for quote containment checks; retain original quote text. Derive video `start_ms/end_ms` from stored segments rather than model output. Compute `topic_key` using trimmed, collapsed, `casefold`ed `topic_label`. Save provider/model/prompt/schema/input hash; replace current analysis/viewpoints/evidence in one transaction and invalidate the publication-day brief. If any current viewpoint is user-edited, require `force=True` before replacement.

- [ ] **Step 5: Run tests to verify they pass**

Run: `python -m pytest tests/test_analysis_schema.py tests/test_analysis_service.py -v`  
Expected: PASS; invalid evidence never reaches the database and edited analyses require confirmation.

- [ ] **Step 6: Commit after Git use is approved**

```bash
git add src/adapters/llm src/schemas/analysis.py src/services/analysis.py src/services/brief_state.py src/pipeline tests/test_analysis_schema.py tests/test_analysis_service.py
git commit -m "feat: extract traceable interpretations and predictions"
```

### Task 7: Current-Version Viewpoint Editing and Exact-Topic Comparison

**Files:**
- Create: `src/services/viewpoints.py`, `src/schemas/viewpoints.py`, `src/api/routes/viewpoints.py`
- Modify: `src/api/app.py`
- Test: `tests/test_viewpoints.py`, `tests/test_viewpoint_api.py`

**Interfaces:**
- Consumes: Task 6 analysis models and `invalidate_for_content`.
- Produces: `ViewpointService.update(principal, viewpoint_id, update: ViewpointUpdate) -> Viewpoint`, `compare(principal, viewpoint_id) -> ViewpointComparison | None`; `PATCH /api/v1/viewpoints/{id}`, `GET /api/v1/viewpoints/{id}/comparison`.

- [ ] **Step 1: Write failing overwrite and comparison tests**

Assert updating changes the same row ID, sets `edited_by_user`, creates no additional viewpoint/version rows, preserves content URL/transcript, validates replacement evidence and invalidates the brief. Comparison tests cover normalized topic matching, nearest earlier prediction, same-timestamp tie by position, and no fuzzy match.

```python
def test_update_overwrites_without_history(viewpoint_service, session, principal, viewpoint):
    updated = viewpoint_service.update(principal, viewpoint.id, valid_update(statement="修订后的观点"))
    assert updated.id == viewpoint.id
    assert updated.edited_by_user is True
    assert session.query(Viewpoint).filter_by(id=viewpoint.id).count() == 1
    assert not inspect(session.get_bind()).has_table("viewpoint_versions")
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_viewpoints.py tests/test_viewpoint_api.py -v`  
Expected: FAIL because viewpoint service/routes do not exist.

- [ ] **Step 3: Implement user-scoped full replacement and comparison**

`ViewpointUpdate` contains every editable field and complete evidence list; omitted required fields fail validation rather than silently retaining stale data. Compare only same-user/source/`topic_key` predictions from earlier-published content, selecting the nearest prior content and highest `position` within it. Return both current/previous evidence and `None` when no exact baseline exists.

- [ ] **Step 4: Add routes and ownership checks**

Return 404 for another user's viewpoint rather than exposing existence. Edits invalidate the content's publication-day brief; original content fields are immutable through this endpoint.

- [ ] **Step 5: Run tests to verify they pass**

Run: `python -m pytest tests/test_viewpoints.py tests/test_viewpoint_api.py -v`  
Expected: PASS, including no history and exact comparison behavior.

- [ ] **Step 6: Commit after Git use is approved**

```bash
git add src/services/viewpoints.py src/schemas/viewpoints.py src/api tests/test_viewpoints.py tests/test_viewpoint_api.py
git commit -m "feat: edit and compare current viewpoints"
```

### Task 8: Timeline, Detail, Search and Job APIs

**Files:**
- Create: `src/services/content_queries.py`, `src/schemas/contents.py`, `src/api/routes/contents.py`, `src/api/routes/jobs.py`
- Modify: `src/api/app.py`
- Test: `tests/test_content_queries.py`, `tests/test_content_api.py`

**Interfaces:**
- Consumes: Tasks 1–7 models and services.
- Produces: `ContentQueryService.list(principal, filters, cursor=None, limit=50) -> ContentPage`, `get_detail(principal, content_id)`, `mark_read(principal, content_id)`, `request_reanalysis(principal, content_id, force: bool)`; content/source-timeline/detail/search/read/reanalysis/job endpoints consumed by frontend.

- [ ] **Step 1: Write failing ordering, pagination, search and access tests**

Create more than 50 library contents with equal publication timestamps, public and private items, multiple viewpoints, and failed jobs. Assert stable `(published_at, id)` keyset pagination, source filtering, title/summary/viewpoint/transcript search, unread counts and no second-user private access. Also assert public content is invisible until present in the current user's library, marking read updates only that user's `LibraryItem`, and reanalysis of an edited viewpoint requires `force=true`.

```python
def test_keyset_pagination_has_no_overlap_or_gap(query_service, principal, sixty_contents):
    first = query_service.list(principal, ContentFilters(), limit=50)
    second = query_service.list(principal, ContentFilters(), cursor=first.next_cursor, limit=50)
    assert len(first.items) == 50 and len(second.items) == 10
    assert {x.id for x in first.items}.isdisjoint({x.id for x in second.items})
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_content_queries.py tests/test_content_api.py -v`  
Expected: FAIL because query services/routes do not exist.

- [ ] **Step 3: Implement portable indexed queries and DTOs**

Routes: `GET /api/v1/contents`, `GET /api/v1/sources/{source_id}/timeline`, `GET /api/v1/contents/{id}`, `POST /api/v1/contents/{id}/read`, `POST /api/v1/sources/{source_id}/read-all`, `POST /api/v1/contents/{id}/reanalyze`, `GET /api/v1/jobs`, `POST /api/v1/jobs/{id}/retry`. Every timeline/detail query joins the current user's `LibraryItem` and applies content visibility. Use opaque validated keyset cursors, indexed source/publication fields and portable SQL text matching; do not introduce SQLite-only FTS. Detail contains paragraphs or ordered transcript segments, current analysis/viewpoints/evidence, availability and canonical source URL. Reanalysis enqueues Task 6's analyze handler with explicit `force`, never runs LLM synchronously in the request.

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_content_queries.py tests/test_content_api.py -v`  
Expected: PASS, including private-content 404 and stable pagination at equal timestamps.

- [ ] **Step 5: Commit after Git use is approved**

```bash
git add src/services/content_queries.py src/schemas/contents.py src/api tests/test_content_queries.py tests/test_content_api.py
git commit -m "feat: expose traceable timeline and detail APIs"
```

### Task 9: Cited Daily Briefs and Publication-Day Invalidation

**Files:**
- Modify: `src/adapters/llm/base.py`, `src/adapters/llm/openai_compatible.py`, `src/jobs/scheduler.py`
- Create: `src/services/briefs.py`, `src/schemas/briefs.py`, `src/pipeline/brief.py`, `src/api/routes/briefs.py`
- Modify: `src/api/app.py`
- Test: `tests/test_briefs.py`, `tests/test_brief_api.py`

**Interfaces:**
- Consumes: Task 6 analysis/brief invalidation, Task 8 content queries, Task 2 jobs.
- Produces: `BriefProvider.summarize(request: BriefRequest) -> BriefResult`, `BriefService.get(principal, date)`, `request_refresh(principal, date)`, `generate(principal, date)`; `GET /api/v1/briefs/{date}`, `POST /api/v1/briefs/{date}/refresh`.

- [ ] **Step 1: Write failing date, citation and invalidation tests**

Use yesterday's backfilled content analyzed today, today's content, and an edited viewpoint. Assert old backfill is excluded, counts are database-derived, every generated item cites valid current viewpoint IDs, uncited output fails, and editing invalidates only the publication-day brief.

```python
def test_backfill_does_not_enter_today_brief(brief_service, principal, old_backfill):
    brief = brief_service.generate(principal, old_backfill.analyzed_at.date())
    assert old_backfill.content_id not in brief.content_ids

def test_edit_marks_publication_day_brief_stale(brief_service, principal, edited_viewpoint):
    assert brief_service.get(principal, edited_viewpoint.publication_date).is_stale is True
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_briefs.py tests/test_brief_api.py -v`  
Expected: FAIL because brief provider/service does not exist.

- [ ] **Step 3: Implement cited generation, fingerprinting and refresh jobs**

Compute content dates from `published_at` in configured timezone, falling back to estimated `imported_at` only when flagged. Store a fingerprint of current viewpoint IDs and update timestamps. Generate text highlights from structured viewpoints only; validate all returned viewpoint IDs against that user/date and replace the cached current brief atomically. Missing/stale GET responses cause the frontend to request a refresh job, not a blocking LLM call inside GET.

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_briefs.py tests/test_brief_api.py -v`  
Expected: PASS, including midnight boundaries, stale fingerprints and rejected uncited text.

- [ ] **Step 5: Commit after Git use is approved**

```bash
git add src/adapters/llm src/services/briefs.py src/schemas/briefs.py src/pipeline/brief.py src/api src/jobs/scheduler.py tests/test_briefs.py tests/test_brief_api.py
git commit -m "feat: generate cited daily research briefs"
```

### Task 10: Independent React Application Shell and Typed API Client

**Files:**
- Create: `web/package.json`, `web/package-lock.json`, `web/tsconfig.json`, `web/vite.config.ts`, `web/index.html`
- Create: `web/src/main.tsx`, `web/src/App.tsx`, `web/src/styles.css`
- Create: `web/src/api/client.ts`, `web/src/api/types.ts`, `web/src/api/hooks.ts`
- Create: `web/src/components/SourceSidebar.tsx`, `web/src/pages/WorkspacePage.tsx`, `web/src/routes.ts`
- Test: `web/src/test/setup.ts`, `web/src/App.test.tsx`, `web/src/api/client.test.ts`

**Interfaces:**
- Consumes: Existing `/api/v1` DTOs from Tasks 3, 8 and 9.
- Produces: Typed `apiClient`, `workspacePath(sourceId?, contentId?)`, `SourceSidebar`, `WorkspacePage`, and routes `/timeline/all`, `/timeline/all/content/:contentId`, `/timeline/sources/:sourceId`, `/timeline/sources/:sourceId/content/:contentId`.

- [ ] **Step 1: Scaffold declared React/Vite test tooling and write failing shell tests**

Use npm with React, TypeScript, Vite, React Router, Vitest, jsdom and Testing Library declared in `web/package.json`. Test API error handling and all/source/content route generation; render sidebar and assert selecting a blogger changes the middle-pane route without replacing the right-pane role.

```tsx
it("switches from all updates to a blogger timeline", async () => {
  render(<App />);
  await userEvent.click(screen.getByRole("button", { name: "宏观观察站" }));
  expect(await screen.findByTestId("blogger-timeline")).toBeInTheDocument();
  expect(screen.getByRole("complementary", { name: "观点详情" })).toBeInTheDocument();
});
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `npm --prefix web test -- --run`  
Expected: FAIL because the shell/components are not implemented.

- [ ] **Step 3: Implement the application shell without Folo business code**

Create a responsive three-pane grid matching the approved mockup; narrow layouts collapse navigation/detail accessibly. Implement typed request/response handling, loading/error/empty states and source unread/error counts. Use text-only rendering for untrusted content and visible Chinese AI/source labels.

- [ ] **Step 4: Run frontend tests and typecheck**

Run: `npm --prefix web test -- --run && npm --prefix web run typecheck`  
Expected: PASS and no TypeScript errors.

- [ ] **Step 5: Commit after Git use is approved**

```bash
git add web
git commit -m "feat: add independent research workspace shell"
```

### Task 11: Daily Brief, All-Updates Timeline and Blogger History UI

**Files:**
- Create: `web/src/components/DailyBrief.tsx`, `web/src/components/ContentTimeline.tsx`, `web/src/components/BloggerTimeline.tsx`
- Create: `web/src/components/SourceManager.tsx`, `web/src/components/ImportDialog.tsx`
- Create: `web/src/hooks/useBrief.ts`, `web/src/hooks/useContents.ts`
- Modify: `web/src/pages/WorkspacePage.tsx`, `web/src/styles.css`
- Test: `web/src/components/DailyBrief.test.tsx`, `web/src/components/ContentTimeline.test.tsx`, `web/src/components/BloggerTimeline.test.tsx`, `web/src/components/SourceManager.test.tsx`, `web/src/components/ImportDialog.test.tsx`

**Interfaces:**
- Consumes: Task 10 routes/client and Tasks 3–4 and 8–9 API DTOs.
- Produces: Default all-updates view with brief/search/reverse-chronological entries; source-selected history; cited brief navigation; and working UI for subscriptions, grouping/enable/sync, single video, WeChat batch URLs and local HTML/text import.

- [ ] **Step 1: Write failing interaction tests**

Cover brief loading/missing/stale/succeeded/failed states, citation clicks selecting content, pagination, local-library search, source history switching, nearest-prior comparison display and “无可比观点”. Test adding/editing/stopping/syncing a subscription and every import type, including partial batch errors. Ensure old backfill counts are not calculated in the browser.

```tsx
it("opens the cited content from a daily brief item", async () => {
  render(<WorkspacePage />);
  await userEvent.click(await screen.findByRole("button", { name: /资金环境改善/ }));
  expect(screen.getByTestId("content-detail-content-1")).toBeInTheDocument();
});
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `npm --prefix web test -- --run`  
Expected: FAIL in the new component suites.

- [ ] **Step 3: Implement brief, source/import and timeline states to match the approved mockup**

Default middle pane places brief above searchable all-content entries. Selecting a source replaces only the middle pane with that source's reverse-chronological history. Brief refresh enqueues a job and polls with cleanup on unmount; every highlight is a button linked to content/viewpoint IDs, not unsupported prose. SourceManager and ImportDialog call the real source/video/WeChat/local endpoints and expose queued/failed feedback. Keep unread counts and source labels visible.

- [ ] **Step 4: Run frontend tests and typecheck**

Run: `npm --prefix web test -- --run && npm --prefix web run typecheck`  
Expected: PASS.

- [ ] **Step 5: Commit after Git use is approved**

```bash
git add web/src
git commit -m "feat: add daily brief and blogger timelines"
```

### Task 12: Evidence Detail, Transcript Navigation, Viewpoint Editing and Job Center

**Files:**
- Create: `web/src/components/ContentDetail.tsx`, `web/src/components/ViewpointList.tsx`, `web/src/components/ViewpointEditForm.tsx`
- Create: `web/src/components/TranscriptView.tsx`, `web/src/components/EvidenceLink.tsx`, `web/src/components/JobCenter.tsx`
- Create: `web/src/utils/sourceLinks.ts`
- Modify: `web/src/pages/WorkspacePage.tsx`, `web/src/styles.css`
- Test: `web/src/components/ContentDetail.test.tsx`, `web/src/components/ViewpointEditForm.test.tsx`, `web/src/components/EvidenceLink.test.tsx`

**Interfaces:**
- Consumes: Task 7 viewpoint PATCH/comparison, Task 8 detail/jobs and Task 10 shell.
- Produces: Evidence-to-paragraph/segment navigation, external timestamp links, complete current-version editing, explicit reanalysis confirmation, and retryable processing status.

- [ ] **Step 1: Write failing evidence, edit and failure-state tests**

Assert transcript/article evidence scrolls to the correct text, external links contain the correct timestamp where supported, complete edits PATCH once and refresh current data, cancel preserves values, and job errors are visible with retry. Assert untrusted HTML renders as text.

```tsx
it("saves the current viewpoint without showing version history", async () => {
  render(<ViewpointEditForm viewpoint={viewpoint} onSaved={vi.fn()} />);
  await userEvent.clear(screen.getByLabelText("观点陈述"));
  await userEvent.type(screen.getByLabelText("观点陈述"), "修订后的观点");
  await userEvent.click(screen.getByRole("button", { name: "保存当前版本" }));
  expect(apiClient.patch).toHaveBeenCalledWith(`/viewpoints/${viewpoint.id}`, expect.objectContaining({ statement: "修订后的观点" }));
  expect(screen.queryByText("版本历史")).not.toBeInTheDocument();
});
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `npm --prefix web test -- --run`  
Expected: FAIL in detail/edit/evidence suites.

- [ ] **Step 3: Implement the fixed right-hand research pane**

Tabs are `观点`, `原文摘要`, `正文／转写`. Display interpretation versus prediction, conditions/time ranges/uncertainty, current/previous comparison evidence, `AI 归纳，需核实` and `已由用户修订`. Opening a detail marks only the current user's `LibraryItem` as read and refreshes unread counts. Evidence clicks reveal and scroll to local source text; external source links remain visible. Editing submits all editable fields and evidence, never mutates original content. Retry calls the job retry route; reanalysis calls the content reanalysis route with explicit `force=true` only after a confirmation that explains current-version overwrite.

- [ ] **Step 4: Run all frontend checks and production build**

Run: `npm --prefix web test -- --run && npm --prefix web run typecheck && npm --prefix web run build`  
Expected: PASS and successful `web/dist` build.

- [ ] **Step 5: Commit after Git use is approved**

```bash
git add web/src
git commit -m "feat: complete evidence and viewpoint editing workflow"
```

### Task 13: Application Composition, Legacy Import and Full Verification

**Files:**
- Modify: `main.py`, `src/api/app.py`, `requirements-dev.txt` if E2E tooling needs adjustment
- Create: `src/services/legacy_import.py`, `src/bootstrap.py`
- Test: `tests/test_legacy_import.py`, `tests/e2e/test_pipeline.py`, `tests/e2e/test_workspace.py`, `tests/e2e/test_real_sources.py`

Use Python Playwright exclusively for browser E2E; do not add a second Node Playwright runner.

**Interfaces:**
- Consumes: Every prior task's public interface.
- Produces: `python main.py start`, `python main.py worker`, `python main.py sync [--subscription-id ID]`, `python main.py import-legacy PATH`; production SPA hosting and automated/real end-to-end acceptance.

- [ ] **Step 1: Write failing composition and legacy-import tests**

Assert `import-legacy` leaves the old SQLite file byte-identical, imports old title/URL/transcript/summary without inventing viewpoints, uses “历史导入” for missing authors, and is idempotent. Assert `start` configures loopback-only API plus one local worker/scheduler and production serves `web/dist` with SPA fallback while `/api/v1` remains API-only.

- [ ] **Step 2: Run composition tests to verify they fail**

Run: `python -m pytest tests/test_legacy_import.py tests/e2e/test_pipeline.py -v`  
Expected: FAIL because composition and legacy import are missing.

- [ ] **Step 3: Implement composition and legacy import**

Keep legacy `data/app.db` read-only and do not silently import on startup. Each legacy import creates the local user's `LibraryItem` and owner-scoped “历史导入” source membership as needed. `start` launches API, worker and scheduler together; `worker` and `sync` support independent operation. Register handlers/providers explicitly, close sessions/subprocesses cleanly, and serve only sanitized built assets. Leave old modules available only as compatibility code with no duplicate pipeline execution.

- [ ] **Step 4: Add full-stack deterministic E2E**

Use a temporary database, real FastAPI/worker/services and built frontend, replacing only external platform/ASR/LLM providers with deterministic fakes. Drive source addition, single-video/article import, discovery, media/transcript, analysis, brief generation, local search, source history, read/unread, evidence navigation, viewpoint edit, reanalysis confirmation, restart recovery and retry through public APIs/browser. Run browser tests in Chromium using Playwright; no `only`/`skip` in the committed deterministic suite.

- [ ] **Step 5: Run the complete deterministic verification**

Run in this order so the browser E2E has both a production frontend and Chromium before the complete Python suite runs:

```bash
npm --prefix web test -- --run
npm --prefix web run typecheck
npm --prefix web run build
python -m playwright install chromium
python -m pytest -q
```

Expected: all PASS; production build exists; no deterministic test depends on external network or a paid API.

- [ ] **Step 6: Exercise real user scenarios**

With user-supplied public URLs and existing valid local credentials, run `REAL_E2E=1 python -m pytest tests/e2e/test_real_sources.py -v -s`. Verify at least one real YouTube/Bilibili subscription cutoff/dedup, one real short video through the configured local ASR and a cloud ASR run when the service supports timestamps, one real WeChat article, structured analysis, source-linked brief, browser edit persistence and restart recovery. Missing real inputs must be reported plainly, not replaced with a passing mock claim.

- [ ] **Step 7: Inspect final security and deliverable behavior**

Check `.env.example` has placeholders, API rejects non-local startup without real auth, logs contain no secrets/cookies/raw LLM responses, no Folo code/icons were copied, old `data/app.db` is unchanged, and the built browser flow matches the approved two-state mockup. Fix and rerun any failed gate before declaring completion.

- [ ] **Step 8: Commit after Git use is approved**

```bash
git add main.py src tests web requirements-dev.txt
git commit -m "feat: complete verified political economy insights MVP"
```

---

## Execution Notes

Tasks 1→2→3 establish the backbone; Tasks 4 and 5 can proceed independently after Task 3, but both must complete before Task 6. Tasks 7–9 build the read/edit/brief API; Tasks 10–12 build the UI strictly against those DTOs. Task 13 is the only point where completion may be claimed, and only after both deterministic and available real-source checks have actually run.
