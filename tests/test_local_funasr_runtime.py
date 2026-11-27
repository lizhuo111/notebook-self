from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from src.adapters.asr.base import ASRError
from src.adapters.asr.local_funasr import LocalFunASRProvider


class PassthroughExtractor:
    def extract(self, input_path, output_path):
        return input_path


def test_local_funasr_uses_relative_paths_in_unicode_workspace(tmp_path, monkeypatch):
    workspace = tmp_path / "新建文件夹"
    workspace.mkdir()
    monkeypatch.chdir(workspace)
    root = workspace / "asr"
    audio = workspace / "audio.wav"
    audio.write_bytes(b"audio")
    commands = []
    fixture = Path(__file__).parent / "fixtures/sample.srt"

    def runner(command, **kwargs):
        commands.append(command)
        return SimpleNamespace(returncode=0, stdout=fixture.read_bytes(), stderr=b"")

    result = LocalFunASRProvider(root, extractor=PassthroughExtractor(), runner=runner).transcribe(audio)

    assert result.text
    command = commands[0]
    assert command[0] == str(Path("asr/runtime/llama-funasr-cli.exe"))
    assert command[command.index("--enc") + 1] == str(Path("asr/gguf/funasr-encoder-f16.gguf"))
    assert command[command.index("-m") + 1] == str(Path("asr/gguf/qwen3-0.6b-q8_0.gguf"))
    assert command[command.index("--vad") + 1] == str(Path("asr/gguf/fsmn-vad.gguf"))
    assert command[command.index("-a") + 1] == "audio.wav"


def test_local_funasr_preserves_windows_locale_diagnostics(tmp_path, monkeypatch):
    monkeypatch.setattr("src.adapters.asr.local_funasr.locale.getpreferredencoding", lambda _: "cp936")
    audio = tmp_path / "audio.wav"
    audio.write_bytes(b"audio")
    calls = []

    def runner(command, **kwargs):
        calls.append(kwargs)
        return SimpleNamespace(returncode=1, stdout=b"", stderr="无法打开新建文件夹".encode("gbk"))

    with pytest.raises(ASRError, match="无法打开新建文件夹"):
        LocalFunASRProvider(tmp_path, extractor=PassthroughExtractor(), runner=runner).transcribe(audio)

    assert "text" not in calls[0]
    assert "encoding" not in calls[0]
