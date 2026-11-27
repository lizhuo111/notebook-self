from __future__ import annotations

import os
import shutil
import subprocess
import wave
from pathlib import Path
from typing import Callable

from src.adapters.asr.base import ASRError


def is_pcm_wav(path: Path) -> bool:
    try:
        if path.stat().st_size <= 44:
            return False
        with wave.open(str(path), "rb") as wav:
            return (
                wav.getnchannels() == 1
                and wav.getsampwidth() == 2
                and wav.getframerate() == 16000
                and wav.getnframes() > 0
            )
    except (OSError, EOFError, wave.Error):
        return False


def ffmpeg_candidate_paths(project_root: Path | None = None) -> list[Path]:
    candidates: list[Path] = []
    for env_var in ("FFMPEG_PATH", "FFMPEG_BIN"):
        configured = os.environ.get(env_var)
        if configured and configured.strip():
            candidates.append(Path(configured.strip()).expanduser())
    if project_root is not None:
        root = Path(project_root)
        binary_names = ("ffmpeg.exe", "ffmpeg") if os.name == "nt" else ("ffmpeg", "ffmpeg.exe")
        for name in binary_names:
            candidates.extend([
                root / "tools" / "ffmpeg" / name,
                root / "data" / "tools" / name,
                root / "asr" / "tools" / name,
                root.parent / ".tools" / "ffmpeg" / "node_modules" / "ffmpeg-static" / name,
            ])
    return candidates


def find_ffmpeg(
    project_root: Path | None = None,
    *,
    command_finder: Callable[[str], str | None] = shutil.which,
) -> Path | None:
    for candidate in ffmpeg_candidate_paths(project_root):
        try:
            resolved = candidate.resolve()
        except OSError:
            resolved = candidate.absolute()
        try:
            if resolved.is_file() and resolved.stat().st_size > 0:
                return resolved
        except OSError:
            continue
    names = ("ffmpeg.exe", "ffmpeg") if os.name == "nt" else ("ffmpeg", "ffmpeg.exe")
    for name in names:
        try:
            found = command_finder(name)
        except OSError:
            found = None
        if found:
            resolved = Path(found)
            try:
                if resolved.is_file() and resolved.stat().st_size > 0:
                    return resolved
            except OSError:
                continue
    return None


class FFmpegAudioExtractor:
    """Cross-platform pure-Python FFmpeg audio extractor (16kHz mono PCM WAV)."""

    def __init__(
        self,
        project_root: Path | None = None,
        *,
        ffmpeg_path: Path | str | None = None,
        runner=subprocess.run,
        command_finder: Callable[[str], str | None] = shutil.which,
    ):
        self.project_root = Path(project_root) if project_root is not None else None
        self.ffmpeg_path = Path(ffmpeg_path) if ffmpeg_path is not None else None
        self.runner = runner
        self.command_finder = command_finder

    def _resolve_ffmpeg(self) -> Path:
        if self.ffmpeg_path is not None:
            return self.ffmpeg_path
        found = find_ffmpeg(self.project_root, command_finder=self.command_finder)
        if found is None:
            raise ASRError("未找到 FFmpeg 可执行文件；请安装 FFmpeg 或设置 FFMPEG_PATH 环境变量")
        return found

    def extract(self, input_path: Path, output_path: Path) -> Path:
        if input_path.suffix.lower() == ".wav" and is_pcm_wav(input_path):
            return input_path
        ffmpeg = self._resolve_ffmpeg()
        command = [
            str(ffmpeg),
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-i",
            str(input_path),
            "-vn",
            "-ac",
            "1",
            "-ar",
            "16000",
            "-c:a",
            "pcm_s16le",
            str(output_path),
        ]
        try:
            result = self.runner(command, capture_output=True, check=False)
        except OSError as error:
            raise ASRError("无法启动 FFmpeg 音频转换器，请检查 FFMPEG_PATH 或安装状态") from error
        if result.returncode != 0:
            stderr = result.stderr.decode("utf-8", errors="replace") if isinstance(result.stderr, bytes) else (result.stderr or "")
            stdout = result.stdout.decode("utf-8", errors="replace") if isinstance(result.stdout, bytes) else (result.stdout or "")
            raise ASRError(f"音频转换失败：{(stderr or stdout).strip()[:1000]}")
        if not is_pcm_wav(output_path):
            raise ASRError("转换后的 WAV 为空或不是 16 kHz 单声道 PCM")
        return output_path
