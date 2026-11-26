from pathlib import Path

from openai import OpenAI

from src.adapters.asr.openai_asr import OpenAIASRProvider
from src.adapters.llm.openai_compatible import OpenAICompatibleProvider
from src.config import Config
from src.schemas.analysis import AnalysisRequest, EvidenceDocument, EvidenceItem


class OpenAIWhisperProvider:
    def __init__(self, client=None):
        self.provider = OpenAIASRProvider(
            client or OpenAI(api_key=Config.OPENAI_API_KEY, base_url=Config.OPENAI_BASE_URL),
            model=Config.ASR_MODEL,
        )

    def transcribe(self, audio_path: str) -> str:
        return self.provider.transcribe(Path(audio_path)).text


class OpenAIGPTProvider:
    def __init__(self, client=None):
        self.provider = OpenAICompatibleProvider(
            client or OpenAI(api_key=Config.OPENAI_API_KEY, base_url=Config.OPENAI_BASE_URL),
            model=Config.LLM_MODEL,
        )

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
