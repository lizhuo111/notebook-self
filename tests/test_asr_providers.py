from __future__ import annotations

import wave
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.adapters.asr.base import ASRError, TimestampUnavailableError
from src.adapters.asr.local_funasr import LocalFunASRProvider, WindowsAudioExtractor, parse_srt
from src.adapters.asr.openai_asr import OpenAIASRProvider
from src.adapters.asr.registry import ASRRegistry
from src.adapters.storage.local import LocalMediaStore


class PassthroughExtractor:
    def extract(self, input_path, output_path):
        return input_path


def test_local_funasr_parses_multiline_srt(tmp_path):
    audio = tmp_path / "audio.m4a"
    audio.write_bytes(b"audio")
    commands = []

    def runner(command, **kwargs):
        commands.append(command)
        return SimpleNamespace(
            returncode=0,
            stdout=Path("tests/fixtures/sample.srt").read_text(encoding="utf-8-sig"),
            stderr="",
        )

    result = LocalFunASRProvider(tmp_path, extractor=PassthroughExtractor(), runner=runner).transcribe(
        audio, language="zh"
    )

    assert [(segment.start_ms, segment.end_ms) for segment in result.segments] == [(610, 5530), (5530, 9000)]
    assert result.segments[0].text == "欢迎大家来体验达摩院推出的\n语音识别模型。"
    assert result.segments[1].text == "第二段包含多行文字。\n这里仍然属于第二段。"
    assert result.text == "欢迎大家来体验达摩院推出的\n语音识别模型。\n第二段包含多行文字。\n这里仍然属于第二段。"
    assert result.provider == "local_funasr"
    assert result.language == "zh"
    assert commands[0][:2] == [str(tmp_path / "runtime/llama-funasr-cli.exe"), "--enc"]
    assert commands[0][-2:] == ["-a", str(audio)] or commands[0][-3:] == ["-a", str(audio), "--srt"]
    assert "--srt" in commands[0]


def test_srt_rejects_malformed_timing():
    with pytest.raises(ASRError, match="时间"):
        parse_srt("1\n00:00:05 --> not-a-time\n不能伪造时间")


def test_local_funasr_rejects_nonzero_cli_exit(tmp_path):
    audio = tmp_path / "audio.wav"
    audio.write_bytes(b"audio")

    def runner(command, **kwargs):
        return SimpleNamespace(returncode=2, stdout="", stderr="invalid model")

    with pytest.raises(ASRError, match="invalid model"):
        LocalFunASRProvider(tmp_path, extractor=PassthroughExtractor(), runner=runner).transcribe(audio)


class FakeTranscriptions:
    def __init__(self, response):
        self.response = response
        self.kwargs = None

    def create(self, **kwargs):
        self.kwargs = kwargs
        kwargs["file"].read()
        return self.response


class FakeCloudClient:
    def __init__(self, response):
        self.audio = SimpleNamespace(transcriptions=FakeTranscriptions(response))


def test_cloud_asr_maps_real_segments_to_milliseconds(tmp_path):
    audio = tmp_path / "audio.m4a"
    audio.write_bytes(b"audio")
    client = FakeCloudClient(
        {
            "text": "云端转写",
            "segments": [
                {"id": 0, "start": 0.61, "end": 2.25, "text": "云端"},
                {"id": 1, "start": 2.25, "end": 4.0, "text": "转写"},
            ],
        }
    )

    result = OpenAIASRProvider(client, model="whisper-1").transcribe(audio, language="zh")

    assert [(item.index, item.start_ms, item.end_ms, item.text) for item in result.segments] == [
        (0, 610, 2250, "云端"),
        (1, 2250, 4000, "转写"),
    ]
    kwargs = client.audio.transcriptions.kwargs
    assert kwargs["response_format"] == "verbose_json"
    assert kwargs["timestamp_granularities"] == ["segment"]
    assert kwargs["language"] == "zh"


def test_cloud_asr_rejects_missing_timestamps(tmp_path):
    audio = tmp_path / "audio.m4a"
    audio.write_bytes(b"audio")
    client = FakeCloudClient({"text": "只有整段文字", "segments": [{"start": None, "end": None, "text": "只有整段文字"}]})

    with pytest.raises(TimestampUnavailableError):
        OpenAIASRProvider(client, model="whisper-1").transcribe(audio, language="zh")


def test_registry_does_not_silently_substitute_asr_provider():
    registry = ASRRegistry({"local": object()}, default_name="local")

    assert registry.get() is registry.providers["local"]
    with pytest.raises(ASRError, match="openai"):
        registry.get("openai")


def test_audio_extractor_converts_unsupported_audio_to_pcm_wav(tmp_path):
    audio = tmp_path / "audio.m4a"
    audio.write_bytes(b"compressed audio")
    output = tmp_path / "converted.wav"
    commands = []

    def runner(command, **kwargs):
        commands.append(command)
        with wave.open(str(output), "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(16000)
            wav.writeframes(b"\x00\x00" * 160)
        return SimpleNamespace(returncode=0, stdout="WAV_PATH=converted.wav", stderr="")

    result = WindowsAudioExtractor(tmp_path, runner=runner).extract(audio, output)

    assert result == output
    with wave.open(str(result), "rb") as wav:
        assert (wav.getnchannels(), wav.getsampwidth(), wav.getframerate()) == (1, 2, 16000)
    assert commands[0][commands[0].index("-InputPath") + 1] == str(audio)
    assert commands[0][commands[0].index("-OutputPath") + 1] == str(output)


def test_audio_extractor_rejects_empty_wav(tmp_path):
    audio = tmp_path / "audio.m4a"
    audio.write_bytes(b"compressed audio")
    output = tmp_path / "converted.wav"

    def runner(command, **kwargs):
        output.write_bytes(b"RIFF")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    with pytest.raises(ASRError, match="WAV"):
        WindowsAudioExtractor(tmp_path, runner=runner).extract(audio, output)


def test_local_media_store_is_content_addressed_and_rejects_traversal(tmp_path):
    source = tmp_path / "source.m4a"
    source.write_bytes(b"same audio")
    other = tmp_path / "other.m4a"
    other.write_bytes(b"same audio")
    store = LocalMediaStore(tmp_path / "media")

    first = store.put(source)
    second = store.put(other)

    assert first.storage_key == second.storage_key
    assert first.size_bytes == 10
    with store.open(first.storage_key) as media:
        assert media.read() == b"same audio"
    store.delete(first.storage_key)
    assert not (tmp_path / "media" / first.storage_key).exists()
    with pytest.raises(ValueError):
        store.open("../outside.m4a")


def test_local_funasr_lock_is_shared_between_provider_instances(tmp_path):
    from threading import Event, Lock, Thread

    audio = tmp_path / "audio.wav"
    audio.write_bytes(b"audio")
    first_started = Event()
    second_started = Event()
    release = Event()
    counter_lock = Lock()
    active = 0
    maximum_active = 0

    def runner(command, **kwargs):
        nonlocal active, maximum_active
        with counter_lock:
            active += 1
            maximum_active = max(maximum_active, active)
            if active == 1:
                first_started.set()
            else:
                second_started.set()
        release.wait(2)
        with counter_lock:
            active -= 1
        return SimpleNamespace(returncode=0, stdout=Path("tests/fixtures/sample.srt").read_text(encoding="utf-8-sig"), stderr="")

    providers = [
        LocalFunASRProvider(tmp_path, extractor=PassthroughExtractor(), runner=runner, lock_path=tmp_path / "funasr.lock")
        for _ in range(2)
    ]
    threads = [Thread(target=provider.transcribe, args=(audio,)) for provider in providers]
    threads[0].start()
    assert first_started.wait(1)
    threads[1].start()
    try:
        assert not second_started.wait(0.2), "第二个 provider 实例同时进入了 FunASR"
    finally:
        release.set()
    for thread in threads:
        thread.join(2)
        assert not thread.is_alive()
    assert maximum_active == 1


def test_ffmpeg_audio_extractor_converts_without_powershell(tmp_path):
    from src.adapters.media.ffmpeg import FFmpegAudioExtractor, find_ffmpeg

    ffmpeg_bin = tmp_path / "tools" / "ffmpeg" / "ffmpeg.exe"
    ffmpeg_bin.parent.mkdir(parents=True)
    ffmpeg_bin.write_bytes(b"fake-ffmpeg")
    assert find_ffmpeg(tmp_path, command_finder=lambda _: None) == ffmpeg_bin.resolve()

    audio = tmp_path / "audio.m4a"
    audio.write_bytes(b"compressed audio")
    output = tmp_path / "converted.wav"
    commands = []

    def runner(command, **kwargs):
        commands.append(command)
        with wave.open(str(output), "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(16000)
            wav.writeframes(b"\x00\x00" * 160)
        return SimpleNamespace(returncode=0, stdout=b"", stderr=b"")

    extractor = FFmpegAudioExtractor(tmp_path, runner=runner, command_finder=lambda _: None)
    result = extractor.extract(audio, output)

    assert result == output
    assert commands[0][0] == str(ffmpeg_bin.resolve())
    assert "-ar" in commands[0] and "16000" in commands[0]
    assert "-ac" in commands[0] and "1" in commands[0]
    # Already-valid 16kHz mono PCM WAV passes through without invoking FFmpeg again.
    assert extractor.extract(output, tmp_path / "second.wav") == output
    assert len(commands) == 1


def test_file_lock_excludes_another_process(tmp_path):
    import subprocess
    import sys

    from src.services.file_lock import FileLock

    lock_path = tmp_path / "shared.lock"
    marker = tmp_path / "child-entered"
    child_code = (
        "from pathlib import Path\n"
        "from src.services.file_lock import FileLock\n"
        f"with FileLock(Path({str(lock_path)!r})):\n"
        f"    Path({str(marker)!r}).write_text('entered')\n"
    )
    with FileLock(lock_path):
        process = subprocess.Popen([sys.executable, "-c", child_code], cwd=Path.cwd())
        assert not marker.exists()
    assert process.wait(timeout=5) == 0
    assert marker.read_text() == "entered"
