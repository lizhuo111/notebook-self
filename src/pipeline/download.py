from src.db.models import Job
from src.services.media import MediaService


class DownloadHandler:
    def __init__(self, service: MediaService):
        self.service = service

    def __call__(self, job: Job) -> None:
        if job.content_id is None:
            raise ValueError("下载任务缺少 content_id")
        self.service.download_content(
            job.content_id,
            job.user_id,
            asr_provider=job.payload.get("asr_provider"),
            batch_id=job.batch_id,
            job_id=job.id,
        )
