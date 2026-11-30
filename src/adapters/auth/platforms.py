from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from http.cookiejar import Cookie, CookieJar
from pathlib import Path
from typing import Any

from src.core.errors import AppError


@dataclass(frozen=True)
class PlatformSpec:
    label: str
    login_url: str
    cookie_domain: str
    required_cookie_names: tuple[str, ...] = ()


PLATFORM_SPECS = {
    "bilibili": PlatformSpec(
        "哔哩哔哩",
        "https://passport.bilibili.com/login",
        "bilibili.com",
        required_cookie_names=("SESSDATA",),
    ),
    "youtube": PlatformSpec("YouTube", "https://www.youtube.com/", "youtube.com"),
    "zhihu": PlatformSpec("知乎", "https://www.zhihu.com/signin", "zhihu.com"),
}


class PlatformAuthError(AppError, RuntimeError):
    status_code = 400


def platform_spec(platform: str) -> PlatformSpec:
    try:
        return PLATFORM_SPECS[platform]
    except KeyError:
        raise PlatformAuthError("仅支持哔哩哔哩、YouTube 和知乎登录") from None


def _domain_matches(domain: str, platform_domain: str) -> bool:
    normalized = domain.lstrip(".").lower()
    return normalized == platform_domain or normalized.endswith(f".{platform_domain}")


class PlatformSessionStore:
    def __init__(self, root: Path):
        self.root = Path(root)

    def _allowed_cookies(self, platform: str, cookies: list[dict[str, Any]]) -> list[dict[str, Any]]:
        spec = platform_spec(platform)
        return [
            dict(cookie)
            for cookie in cookies
            if isinstance(cookie, dict)
            and isinstance(cookie.get("name"), str)
            and isinstance(cookie.get("value"), str)
            and isinstance(cookie.get("domain"), str)
            and _domain_matches(cookie["domain"], spec.cookie_domain)
        ]

    def _path(self, platform: str) -> Path:
        platform_spec(platform)
        return self.root / "sessions" / f"{platform}.json"

    def profile_dir(self, platform: str) -> Path:
        platform_spec(platform)
        return self.root / "profiles" / platform

    def _read(self, platform: str) -> dict[str, Any]:
        path = self._path(platform)
        if not path.exists():
            return {}
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            raise PlatformAuthError("保存的登录状态无法读取，请清除后重新登录") from None
        if not isinstance(value, dict) or not isinstance(value.get("cookies"), list):
            raise PlatformAuthError("保存的登录状态格式无效，请清除后重新登录")
        return value

    @staticmethod
    def _has_required_auth_cookies(platform: str, cookies: list[dict[str, Any]]) -> bool:
        required = platform_spec(platform).required_cookie_names
        if not required:
            return bool(cookies)
        now = datetime.now(UTC).timestamp()
        present: set[str] = set()
        for cookie in cookies:
            value = str(cookie.get("value") or "").strip()
            if not value:
                continue
            try:
                expires = int(cookie.get("expires", -1))
            except (TypeError, ValueError):
                continue
            if expires > 0 and expires <= now:
                continue
            present.add(str(cookie.get("name") or ""))
        return any(name in present for name in required)

    def save(self, platform: str, cookies: list[dict[str, Any]]) -> datetime:
        spec = platform_spec(platform)
        allowed = self._allowed_cookies(platform, cookies)
        if not allowed or not self._has_required_auth_cookies(platform, allowed):
            raise PlatformAuthError(f"尚未检测到{spec.label}有效登录状态，请在登录窗口完成登录后再保存")
        saved_at = datetime.now(UTC)
        path = self._path(platform)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary_name = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=path.parent,
                prefix=f".{platform}-",
                suffix=".tmp",
                delete=False,
            ) as temporary:
                temporary_name = temporary.name
                json.dump({"version": 1, "saved_at": saved_at.isoformat(), "cookies": allowed}, temporary)
            os.chmod(temporary_name, 0o600)
            os.replace(temporary_name, path)
        except OSError:
            if temporary_name:
                Path(temporary_name).unlink(missing_ok=True)
            raise PlatformAuthError("无法保存登录状态，请检查数据目录权限") from None
        return saved_at

    def cookies(self, platform: str) -> list[dict[str, Any]]:
        return self._allowed_cookies(platform, self._read(platform).get("cookies", []))

    def cookie_jar(self, platform: str) -> CookieJar | None:
        cookies = self.cookies(platform)
        if not self._has_required_auth_cookies(platform, cookies):
            return None
        return self._cookie_jar(cookies)

    @staticmethod
    def _cookie_jar(cookies: list[dict[str, Any]]) -> CookieJar | None:
        if not cookies:
            return None
        jar = CookieJar()
        for value in cookies:
            try:
                expires = int(value.get("expires", -1))
                if expires > 0 and expires <= datetime.now(UTC).timestamp():
                    continue
                jar.set_cookie(Cookie(
                    version=0,
                    name=str(value["name"]),
                    value=str(value["value"]),
                    port=None,
                    port_specified=False,
                    domain=str(value["domain"]),
                    domain_specified=str(value["domain"]).startswith("."),
                    domain_initial_dot=str(value["domain"]).startswith("."),
                    path=str(value.get("path") or "/"),
                    path_specified=True,
                    secure=bool(value.get("secure", False)),
                    expires=expires if expires > 0 else None,
                    discard=expires <= 0,
                    comment=None,
                    comment_url=None,
                    rest={"HttpOnly": bool(value.get("httpOnly", False))},
                ))
            except (KeyError, TypeError, ValueError):
                raise PlatformAuthError("保存的登录状态包含无效 Cookie，请清除后重新登录") from None
        return jar if len(jar) else None

    def status(self, platform: str) -> dict[str, Any]:
        spec = platform_spec(platform)
        data = self._read(platform)
        allowed = self._allowed_cookies(platform, data.get("cookies", []))
        cookie_jar = self._cookie_jar(allowed) if self._has_required_auth_cookies(platform, allowed) else None
        cookie_count = len(cookie_jar) if cookie_jar is not None else 0
        saved_at = data.get("saved_at") if cookie_count else None
        return {
            "platform": platform,
            "label": spec.label,
            "session_saved": bool(cookie_count),
            "cookie_count": cookie_count,
            "saved_at": saved_at,
        }

    def clear(self, platform: str) -> None:
        try:
            self._path(platform).unlink(missing_ok=True)
        except OSError:
            raise PlatformAuthError("无法清除登录状态，请关闭应用后重试") from None
