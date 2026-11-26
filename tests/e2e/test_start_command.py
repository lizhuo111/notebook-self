from __future__ import annotations

import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest


@pytest.mark.e2e()
def test_real_start_command_serves_frontend_and_runs_worker(tmp_path):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    root = Path(__file__).resolve().parents[2]
    environment = os.environ.copy()
    environment.update({
        "DATABASE_URL": f"sqlite:///{tmp_path / 'started.db'}",
        "DATA_DIR": str(tmp_path / "data"),
        "AUDIO_DIR": str(tmp_path / "audio"),
        "MEDIA_DIR": str(tmp_path / "media"),
        "HOST": "127.0.0.1",
        "PORT": str(port),
        "SCHEDULER_POLL_SECONDS": "3600",
    })
    url = f"http://127.0.0.1:{port}"
    with (tmp_path / "start.log").open("w+", encoding="utf-8") as log:
        process = subprocess.Popen(
            [sys.executable, "main.py", "start"],
            cwd=root,
            env=environment,
            stdout=log,
            stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0,
        )
        try:
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    break
                try:
                    if httpx.get(f"{url}/api/v1/health", timeout=0.3).json().get("status") == "ok":
                        break
                except (httpx.HTTPError, ValueError):
                    time.sleep(0.1)
            else:
                pytest.fail("python main.py start 未在 30 秒内启动")
            assert process.poll() is None, "启动命令提前退出"
            homepage = httpx.get(url, timeout=5)
            homepage.raise_for_status()
            assert '<div id="root"></div>' in homepage.text
            health = httpx.get(f"{url}/api/v1/health", timeout=5).json()
            assert {"general", "transcribe-1", "scheduler"} <= health["workers"].keys()
            assert all(state["running"] for state in health["workers"].values())
            queued = httpx.post(f"{url}/api/v1/briefs/2026-11-26/refresh", timeout=5)
            queued.raise_for_status()
            job_id = queued.json()["id"]
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline:
                job = httpx.get(f"{url}/api/v1/jobs/{job_id}", timeout=5).json()
                if job["status"] == "succeeded":
                    break
                assert job["status"] != "failed", job["last_error"]
                time.sleep(0.1)
            assert job["status"] == "succeeded"
            process.send_signal(signal.CTRL_BREAK_EVENT if os.name == "nt" else signal.SIGINT)
            assert process.wait(timeout=20) == (3 if os.name == "nt" else 0)
            log.flush()
            log.seek(0)
            assert "Finished server process" in log.read()
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=10)
            log.seek(0)
            output = log.read()
            if process.returncode != 0:
                print(output[-8000:])
