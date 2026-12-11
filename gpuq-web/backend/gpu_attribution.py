"""Best-effort GPU process attribution helpers."""

from models import Job, JobStatus


def attach_gpuq_attribution(server_name: str, metrics: list[dict]) -> list[dict]:
    """Report card reservations separately from verified process ownership."""
    running = Job.query.filter_by(server_name=server_name, status=JobStatus.RUNNING).all()
    by_gpu: dict[int, list[Job]] = {}
    for job in running:
        for gpu_id in job.gpu_list():
            by_gpu.setdefault(gpu_id, []).append(job)

    for gpu in metrics:
        jobs = by_gpu.get(gpu.get("gpu_index"), [])
        if jobs:
            gpu["gpuq_jobs"] = [{"id": job.id, "name": job.name, "soft_overlap": "soft_gpu_overlap=1" in (job.notes or "")} for job in jobs]
        sessions = {job.id:job.screen_session for job in jobs if job.screen_session}
        for proc in gpu.get("processes", []):
            proc["display_user"] = proc.get("user") or "unknown"
            if not proc.get("session") or sessions.get(proc.get("job_id")) != proc["session"]:
                proc["job_id"] = None
    return metrics
