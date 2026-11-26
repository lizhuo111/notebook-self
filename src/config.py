import os
from dotenv import load_dotenv

load_dotenv()

class Config:
    OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
    OPENAI_BASE_URL = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1")
    LLM_MODEL = os.getenv("LLM_MODEL", "gpt-4o-mini")
    ASR_MODEL = os.getenv("ASR_MODEL", "whisper-1")
    DATA_DIR = os.getenv("DATA_DIR", "data")
    AUDIO_DIR = os.getenv("AUDIO_DIR", "data/audio")

    @classmethod
    def init_dirs(cls):
        os.makedirs(cls.DATA_DIR, exist_ok=True)
        os.makedirs(cls.AUDIO_DIR, exist_ok=True)
