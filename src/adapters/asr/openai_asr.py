from __future__ import annotations

from pathlib import Path

from src.adapters.asr.base import ASRError, TimestampUnavailableError, TranscriptResult, TranscriptSegmentInput


class OpenAIASRProvider:
    def __init__(self, client, model: str = "whisper-1"):
        self.client = client
        self.model = model

    def transcribe(self, audio_path: Path, *, language: str | None = None) -> TranscriptResult:
        with audio_path.open("rb") as audio:
            response = self.client.audio.transcriptions.create(
                file=audio,
                model=self.model,
                response_format="verbose_json",
                timestamp_granularities=["segment"],
                language=language,
            )
        data = response.model_dump() if hasattr(response, "model_dump") else response
        raw_segments = data.get("segments") if isinstance(data, dict) else None
        if not raw_segments:
            raise TimestampUnavailableError("云端 ASR 没有返回 segment 时间戳；请选择支持时间戳的服务")
        segments = []
        for index, raw in enumerate(raw_segments):
            start, end = raw.get("start"), raw.get("end")
            if not isinstance(start, (int, float)) or not isinstance(end, (int, float)):
                raise TimestampUnavailableError("云端 ASR 转写段缺少开始或结束时间；不会生成整段伪造时间戳")
            text = str(raw.get("text") or "").strip()
            if not text:
                raise ASRError("云端 ASR 返回了空转写段")
            segments.append(
                TranscriptSegmentInput(
                    index=index,
                    start_ms=round(start * 1000),
                    end_ms=round(end * 1000),
                    text=text,
                )
            )
        return TranscriptResult(
            text=str(data.get("text") or "\n".join(segment.text for segment in segments)),
            segments=segments,
            provider="openai",
            model=self.model,
            language=language,
        )
