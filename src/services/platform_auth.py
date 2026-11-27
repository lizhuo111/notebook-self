from __future__ import annotations

import os
import shutil
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from src.adapters.auth.platforms import PLATFORM_SPECS, PlatformAuthError, PlatformSessionStore, platform_spec
from src.config import get_settings


@dataclass
class LoginRun:
    finish: threading.Event = field(default_factory=threading.Event)
    done: threading.Event = field(default_factory=threading.Event)
    save: bool = False
    state: str = "opening"
    error: str | None = None


def _installed_browser() -> str | None:
    candidates = [
        os.environ.get("PROGRAMFILES(X86)", "") + r"\Microsoft\Edge\Application\msedge.exe",
        os.environ.get("PROGRAMFILES", "") + r"\Microsoft\Edge\Application\msedge.exe",
        os.environ.get("PROGRAMFILES", "") + r"\Google\Chrome\Application\chrome.exe",
        os.environ.get("PROGRAMFILES(X86)", "") + r"\Google\Chrome\Application\chrome.exe",
        os.environ.get("LOCALAPPDATA", "") + r"\Google\Chrome\Application\chrome.exe",
    ]
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return candidate
    for command in ("msedge", "chrome", "chromium"):
        found = shutil.which(command)
        if found:
            return found
    return None


class PlatformAuthService:
    def __init__(self, store: PlatformSessionStore | None = None):
        self.store = store or PlatformSessionStore(get_settings().auth_dir)
        self._runs: dict[str, LoginRun] = {}
        self._lock = threading.Lock()

    def _status(self, platform: str) -> dict[str, Any]:
        status = self.store.status(platform)
        with self._lock:
            run = self._runs.get(platform)
            state = run.state if run else "idle"
            error = run.error if run else None
        return {**status, "state": state, "error": error}

    def list_status(self) -> list[dict[str, Any]]:
        return [self._status(platform) for platform in PLATFORM_SPECS]

    def status(self, platform: str) -> dict[str, Any]:
        platform_spec(platform)
        return self._status(platform)

    def start_login(self, platform: str) -> dict[str, Any]:
        spec = platform_spec(platform)
        with self._lock:
            current = self._runs.get(platform)
            if current is None or current.done.is_set():
                run = LoginRun()
                self._runs[platform] = run
                thread = threading.Thread(
                    target=self._run_login,
                    args=(platform, spec.login_url, run),
                    name=f"{platform}-login",
                    daemon=True,
                )
                thread.start()
        return self.status(platform)

    def finish_login(self, platform: str) -> dict[str, Any]:
        platform_spec(platform)
        with self._lock:
            run = self._runs.get(platform)
        if run is None:
            if self.store.status(platform)["session_saved"]:
                return self._status(platform)
            raise PlatformAuthError("请先打开登录窗口")
        if run.state == "error":
            raise PlatformAuthError(run.error or "登录窗口已关闭，请重新打开")
        run.save = True
        run.finish.set()
        if not run.done.wait(timeout=20):
            raise PlatformAuthError("正在保存登录状态，请稍后重试")
        if run.error:
            raise PlatformAuthError(run.error)
        return self._status(platform)

    def clear_session(self, platform: str) -> dict[str, Any]:
        platform_spec(platform)
        with self._lock:
            run = self._runs.get(platform)
            if run is not None and not run.done.is_set():
                run.save = False
                run.finish.set()
                if not run.done.wait(timeout=20):
                    raise PlatformAuthError("登录窗口仍在关闭，请稍后重试")
        with self._lock:
            self._runs.pop(platform, None)
        self.store.clear(platform)
        profile = self.store.profile_dir(platform)
        try:
            if profile.exists():
                shutil.rmtree(profile)
        except OSError:
            raise PlatformAuthError("登录 Cookie 已清除，但浏览器数据目录仍被占用，请关闭登录窗口后重试") from None
        return self._status(platform)

    def _run_login(self, platform: str, login_url: str, run: LoginRun) -> None:
        try:
            from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
            from playwright.sync_api import sync_playwright

            with sync_playwright() as playwright:
                context = playwright.chromium.launch_persistent_context(
                    user_data_dir=str(self.store.profile_dir(platform)),
                    headless=False,
                    executable_path=_installed_browser(),
                    accept_downloads=False,
                    no_viewport=True,
                )
                try:
                    def browser_closed():
                        if not run.finish.is_set() and not run.done.is_set():
                            run.state = "error"
                            run.error = "登录窗口已关闭，请重新打开登录"
                            run.finish.set()

                    context.on("close", browser_closed)
                    page = context.pages[0] if context.pages else context.new_page()
                    try:
                        page.goto(login_url, wait_until="domcontentloaded", timeout=60000)
                    except PlaywrightTimeoutError:
                        pass
                    run.state = "waiting_for_login"
                    run.finish.wait()
                    if run.save:
                        run.state = "saving"
                        self.store.save(platform, context.cookies())
                        run.state = "saved"
                finally:
                    context.close()
        except Exception as error:
            run.state = "error"
            if isinstance(error, PlatformAuthError):
                run.error = str(error)
            else:
                run.error = "无法打开登录浏览器。请运行 setup.ps1 安装浏览器组件后重试"
        finally:
            run.done.set()
