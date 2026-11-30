from src.db.models import Job
from src.services.transcripts import TranscriptionService


class TranscribeHandler:
    def __init__(self, service: TranscriptionService):
        self.service = service

    def __call__(self, job: Job) -> None:
        if job.content_id is None:
            raise ValueError("转写任务缺少 content_id")
        provider_name = job.payload.get("asr_provider")
        self.service.transcribe_content(
            job.content_id,
            provider_name,
            user_id=job.user_id,
            batch_id=job.batch_id,
            job_id=job.id,
        )
