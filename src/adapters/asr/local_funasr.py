from __future__ import annotations

import locale
import os
import re
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Protocol

from src.adapters.asr.base import ASRError, TranscriptResult, TranscriptSegmentInput
from src.adapters.media.ffmpeg import FFmpegAudioExtractor, find_ffmpeg, is_pcm_wav
from src.config import get_settings


TIMING = re.compile(r"(\d+:\d{2}:\d{2}[,.]\d{3})\s+-->\s+(\d+:\d{2}:\d{2}[,.]\d{3})(?:\s+.*)?")


def _cli_path(path: Path) -> str:
    try:
        return str(path.resolve().relative_to(Path.cwd().resolve()))
    except ValueError:
        return str(path)


def _decode_diagnostics(value: str | bytes | None) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    preferred = locale.getpreferredencoding(False)
    for encoding in dict.fromkeys(("utf-8", preferred)):
        try:
            return value.decode(encoding)
        except UnicodeDecodeError:
            pass
    return value.decode(preferred, errors="replace")


def _decode_srt(value: str | bytes | None) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    try:
        return value.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise ASRError("FunASR 输出不是有效的 UTF-8 SRT") from error


def _milliseconds(value: str) -> int:
    match = re.fullmatch(r"(\d+):(\d{2}):(\d{2})[,.](\d{3})", value)
    if match is None:
        raise ASRError(f"SRT 时间格式无效：{value}")
    hours, minutes, seconds, milliseconds = map(int, match.groups())
    if minutes >= 60 or seconds >= 60:
        raise ASRError(f"SRT 时间格式无效：{value}")
    return ((hours * 60 + minutes) * 60 + seconds) * 1000 + milliseconds


def parse_srt(markup: str) -> TranscriptResult:
    segments = []
    for block in re.split(r"\r?\n\r?\n", markup.lstrip("\ufeff").strip()):
        lines = block.splitlines()
        if len(lines) < 3 or not lines[0].strip().isdigit():
            raise ASRError("FunASR 输出不是有效的 SRT")
        timing = TIMING.fullmatch(lines[1].strip())
        if timing is None:
            raise ASRError(f"SRT 时间段无效：{lines[1]}")
        start_ms, end_ms = _milliseconds(timing.group(1)), _milliseconds(timing.group(2))
        text = "\n".join(lines[2:]).strip()
        if end_ms <= start_ms:
            raise ASRError("SRT 结束时间必须晚于开始时间")
        if not text:
            raise ASRError("SRT 时间段缺少文本")
        segments.append(TranscriptSegmentInput(index=len(segments), start_ms=start_ms, end_ms=end_ms, text=text))
    if not segments:
        raise ASRError("FunASR 没有输出带时间戳的转写")
    return TranscriptResult(
        text="\n".join(segment.text for segment in segments),
        segments=segments,
        provider="local_funasr",
        model="qwen3-0.6b-q8_0",
        language=None,
    )


class AudioExtractor(Protocol):
    def extract(self, input_path: Path, output_path: Path) -> Path: ...


class WindowsAudioExtractor(AudioExtractor):
    def __init__(self, root: Path, runner=subprocess.run, powershell: str = "powershell"):
        self.root = Path(root)
        self.runner = runner
        self.powershell = powershell

    @staticmethod
    def _is_pcm_wav(path: Path) -> bool:
        return is_pcm_wav(path)

    def extract(self, input_path: Path, output_path: Path) -> Path:
        if input_path.suffix.lower() == ".wav" and self._is_pcm_wav(input_path):
            return input_path
        command = [
            self.powershell,
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(self.root / "tools/Extract-Audio.ps1"),
            "-InputPath",
            str(input_path),
            "-OutputPath",
            str(output_path),
        ]
        try:
            result = self.runner(command, capture_output=True, text=True, encoding="utf-8", check=False)
        except OSError as error:
            raise ASRError("无法启动 Windows 音频转换器，请确认 PowerShell 可用") from error
        if result.returncode != 0:
            raise ASRError(f"音频转换失败：{(result.stderr or result.stdout).strip()[:1000]}")
        if not self._is_pcm_wav(output_path):
            raise ASRError("转换后的 WAV 为空或不是 16 kHz 单声道 PCM")
        return output_path


def _default_audio_extractor(root: Path, runner=subprocess.run) -> AudioExtractor:
    project_root = root.parent if root.name == "asr" else root
    if find_ffmpeg(project_root) is not None or os.name != "nt":
        return FFmpegAudioExtractor(project_root, runner=runner)
    return WindowsAudioExtractor(root, runner=runner)


class LocalFunASRProvider:
    def __init__(
        self,
        root: Path | None = None,
        extractor: AudioExtractor | None = None,
        runner=subprocess.run,
        lock_path: Path | None = None,
    ):
        from src.services.file_lock import FileLock

        self.root = Path(root) if root is not None else get_settings().funasr_root
        self.extractor = extractor or _default_audio_extractor(self.root, runner=runner)
        self.runner = runner
        self._lock = FileLock(lock_path or self.root / ".funasr.lock")

    def _runtime_executable(self) -> Path:
        exe = self.root / "runtime/llama-funasr-cli.exe"
        if os.name == "nt" or exe.exists():
            return exe
        return self.root / "runtime/llama-funasr-cli"

    def transcribe(self, audio_path: Path, *, language: str | None = None) -> TranscriptResult:
        with TemporaryDirectory(prefix="insights-funasr-") as directory:
            wav_path = self.extractor.extract(audio_path, Path(directory) / "audio.wav")
            command = [
                _cli_path(self._runtime_executable()),
                "--enc",
                _cli_path(self.root / "gguf/funasr-encoder-f16.gguf"),
                "-m",
                _cli_path(self.root / "gguf/qwen3-0.6b-q8_0.gguf"),
                "--vad",
                _cli_path(self.root / "gguf/fsmn-vad.gguf"),
                "-a",
                _cli_path(wav_path),
                "--srt",
            ]
            with self._lock:
                try:
                    completed = self.runner(
                        command,
                        capture_output=True,
                        check=False,
                    )
                except OSError as error:
                    raise ASRError("无法启动本地 FunASR，请检查运行程序和 GGUF 模型路径") from error
        if completed.returncode != 0:
            diagnostics = _decode_diagnostics(completed.stderr) or _decode_diagnostics(completed.stdout)
            raise ASRError(f"FunASR 转写失败：{diagnostics.strip()[:1000]}")
        result = parse_srt(_decode_srt(completed.stdout))
        return TranscriptResult(
            text=result.text,
            segments=result.segments,
            provider="local_funasr",
            model="qwen3-0.6b-q8_0",
            language=language,
        )
