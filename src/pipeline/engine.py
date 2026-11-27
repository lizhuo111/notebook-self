from pathlib import Path

from openai import OpenAI

from src.adapters.asr.openai_asr import OpenAIASRProvider
from src.adapters.llm.openai_compatible import OpenAICompatibleProvider
from src.config import get_settings
from src.schemas.analysis import AnalysisRequest, EvidenceDocument, EvidenceItem


def _openai_client(settings) -> OpenAI:
    api_key = settings.openai_api_key.get_secret_value() if settings.openai_api_key else None
    return OpenAI(api_key=api_key, base_url=settings.openai_base_url)


class OpenAIWhisperProvider:
    def __init__(self, client=None):
        settings = get_settings()
        self.provider = OpenAIASRProvider(client or _openai_client(settings), model=settings.asr_model)

    def transcribe(self, audio_path: str) -> str:
        return self.provider.transcribe(Path(audio_path)).text


class OpenAIGPTProvider:
    def __init__(self, client=None):
        settings = get_settings()
        self.provider = OpenAICompatibleProvider(client or _openai_client(settings), model=settings.llm_model)

    def summarize(self, text: str) -> str:
        paragraphs = [line.strip() for line in text.splitlines() if line.strip()]
        if not paragraphs:
            raise ValueError("旧版摘要输入不能为空")
        result = self.provider.analyze(
            AnalysisRequest(
                title="旧版导入",
                author="历史导入",
                platform="legacy",
                published_at=None,
                document=EvidenceDocument(
                    items=[
                        EvidenceItem(evidence_id=f"paragraph:{index}", text=paragraph)
                        for index, paragraph in enumerate(paragraphs)
                    ]
                ),
            )
        )
        return result.summary
