from abc import ABC, abstractmethod
from openai import OpenAI
from src.config import Config

class ASRProvider(ABC):
    @abstractmethod
    def transcribe(self, audio_path: str) -> str:
        pass

class OpenAIWhisperProvider(ASRProvider):
    def __init__(self):
        self.client = OpenAI(api_key=Config.OPENAI_API_KEY, base_url=Config.OPENAI_BASE_URL)

    def transcribe(self, audio_path: str) -> str:
        with open(audio_path, "rb") as audio_file:
            transcript = self.client.audio.transcriptions.create(
                model=Config.ASR_MODEL,
                file=audio_file
            )
            return transcript.text

class LLMProvider(ABC):
    @abstractmethod
    def summarize(self, text: str) -> str:
        pass

class OpenAIGPTProvider(LLMProvider):
    def __init__(self):
        self.client = OpenAI(api_key=Config.OPENAI_API_KEY, base_url=Config.OPENAI_BASE_URL)

    def summarize(self, text: str) -> str:
        response = self.client.chat.completions.create(
            model=Config.LLM_MODEL,
            messages=[
                {"role": "system", "content": "你是一个专业的总结助手。请分析提供的视频文字内容，提取其核心观点，以条目形式输出。请确保输出使用 UTF-8 编码，内容清晰、准确，不要包含乱码。"},
                {"role": "user", "content": text}
            ]
        )
        return response.choices[0].message.content
