import threading
import time
from typing import Dict, Optional


class DownloadManager:
    """Thread-safe manager for download jobs.

    jobs: Dict[job_id, {status, progress, file_path, message, meta, created_at}]
    """
    def __init__(self):
        self.lock = threading.RLock()
        self.jobs: Dict[str, Dict] = {}

    def create_job(self, job_id: str, meta: Dict):
        with self.lock:
            self.jobs[job_id] = {
                "status": "queued",
                "progress": 0,
                "file_path": None,
                "message": None,
                "meta": meta,
                "created_at": time.time(),
            }

    def update_progress(self, job_id: str, progress: int, message: Optional[str] = None):
        with self.lock:
            job = self.jobs.get(job_id)
            if not job:
                return
            job["status"] = "running"
            job["progress"] = max(0, min(100, int(progress)))
            if message:
                job["message"] = message

    def finish_job(self, job_id: str, file_path: str):
        with self.lock:
            job = self.jobs.get(job_id)
            if not job:
                return
            job["status"] = "completed"
            job["progress"] = 100
            job["file_path"] = file_path
            job["message"] = "completed"

    def fail_job(self, job_id: str, message: str):
        with self.lock:
            job = self.jobs.get(job_id)
            if not job:
                return
            job["status"] = "failed"
            job["message"] = message

    def get_job(self, job_id: str):
        with self.lock:
            # Return a shallow copy to avoid callers mutating internal state
            job = self.jobs.get(job_id)
            return dict(job) if job is not None else None

    def cleanup_older_than(self, seconds: int = 3600):
        with self.lock:
            now = time.time()
            to_delete = [jid for jid, j in self.jobs.items() if (now - j.get("created_at", now)) > seconds]
            for jid in to_delete:
                job = self.jobs.pop(jid, None)
                # Do not attempt to remove files here; caller may handle it