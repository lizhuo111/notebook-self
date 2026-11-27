from __future__ import annotations

from datetime import UTC
from uuid import UUID

import pytest
from sqlalchemy import inspect
from sqlalchemy.exc import IntegrityError

from src.config import get_settings
from src.db.models import Content, User


def test_local_principal_is_stable(principal_factory, session):
    first = principal_factory()
    second = principal_factory()

    assert first.user_id == second.user_id
    assert first.display_name == "Local User"
    assert session.query(User).count() == 1


def test_settings_have_safe_local_defaults(monkeypatch):
    for name in ("DATABASE_URL", "HOST", "PORT", "TIMEZONE", "ASR_PROVIDER", "LOCAL_ASR_CONCURRENCY", "CHUNK_SIZE"):
        monkeypatch.delenv(name, raising=False)
    get_settings.cache_clear()
    try:
        settings = get_settings()
        assert settings.database_url == "sqlite:///data/insights.db"
        assert settings.host == "127.0.0.1"
        assert settings.port == 8765
        assert settings.timezone == "Asia/Shanghai"
        assert settings.asr_provider == "local"
        assert settings.local_asr_concurrency == 1
        assert settings.chunk_size == 24000
    finally:
        get_settings.cache_clear()


def test_models_use_uuid_and_timezone_aware_utc(content_factory, session):
    content = content_factory()
    session.commit()
    session.refresh(content)

    assert isinstance(content.id, UUID)
    assert isinstance(content.source_id, UUID)
    assert content.created_at.tzinfo is not None
    assert content.created_at.utcoffset() == UTC.utcoffset(None)
    assert content.published_at.utcoffset() == UTC.utcoffset(None)


def test_public_platform_external_id_is_unique(content_factory):
    content_factory(platform="youtube", external_id="same-video")
    with pytest.raises(IntegrityError):
        content_factory(platform="youtube", external_id="same-video")


def test_private_owner_content_hash_is_unique(content_factory, source_factory, user_factory):
    owner = user_factory()
    source = source_factory(
        platform="wechat",
        external_id=None,
        visibility="private",
        owner_user_id=owner.id,
    )
    content_factory(source=source, external_id=None, content_hash="a" * 64)
    with pytest.raises(IntegrityError):
        content_factory(source=source, external_id=None, content_hash="a" * 64)


def test_no_viewpoint_version_model_exists(engine):
    assert not inspect(engine).has_table("viewpoint_versions")


def test_importing_app_and_services_has_no_database_side_effects(tmp_path):
    import os
    import subprocess
    import sys
    from pathlib import Path

    env = os.environ.copy()
    db_path = tmp_path / "should-not-exist.db"
    env["DATABASE_URL"] = f"sqlite:///{db_path.as_posix()}"
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1])
    code = (
        "import src.db.session, src.api.app, src.services.sources, src.bootstrap; "
        "assert src.db.session.get_default_engine.cache_info().currsize == 0"
    )
    result = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    assert not db_path.exists()


def test_build_services_propagates_injected_settings_without_global_leaks(tmp_path):
    from src.bootstrap import build_services
    from src.config import Settings

    auth_dir = tmp_path / "custom-auth"
    settings = Settings(
        _env_file=None,
        database_url=f"sqlite:///{(tmp_path / 'injected.db').as_posix()}",
        timezone="UTC",
        auth_dir=auth_dir,
    )
    services = build_services(settings=settings)
    try:
        assert services.brief_service.timezone.key == "UTC"
        assert services.analysis_service.timezone_name == "UTC"
        assert services.viewpoint_service.timezone_name == "UTC"
        assert services.platform_auth_service.store.root == auth_dir
        assert services.bilibili_qr_service.store.root == auth_dir
        for adapter in services.source_service.registry.adapters:
            assert adapter.session_store.root == auth_dir
    finally:
        services.close()

