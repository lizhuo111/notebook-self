from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol


class ASRError(RuntimeError):
    pass


class TimestampUnavailableError(ASRError):
    pass


@dataclass(frozen=True)
class TranscriptSegmentInput:
    index: int
    start_ms: int
    end_ms: int
    text: str


@dataclass(frozen=True)
class TranscriptResult:
    text: str
    segments: list[TranscriptSegmentInput]
    provider: str
    model: str
    language: str | None

    def __post_init__(self):
        if not self.segments:
            raise TimestampUnavailableError("转写结果没有可用的时间段")
        for position, segment in enumerate(self.segments):
            if segment.index != position:
                raise ASRError("转写段序号必须从 0 开始连续排列")
            if segment.start_ms < 0 or segment.end_ms <= segment.start_ms:
                raise ASRError("转写段必须有有效的开始和结束时间")
            if not segment.text.strip():
                raise ASRError("转写段文本不能为空")


class ASRProvider(Protocol):
    def transcribe(self, audio_path: Path, *, language: str | None = None) -> TranscriptResult: ...
