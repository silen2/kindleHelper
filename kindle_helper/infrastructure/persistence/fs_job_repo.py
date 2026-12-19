from __future__ import annotations

import shutil
from pathlib import Path
from typing import Optional

from ...domain.entities.manga_job import MangaJob
from ...domain.services.book_naming import sanitize_filename
from ...domain.value_objects import JobState
from ..paths import JOBS_DIR, OUTPUT_DIR


class FileSystemJobRepository:
    """Portable filesystem implementation of JobRepository (`data/jobs/<id>/job.json` + `output/`)."""

    def __init__(self, jobs_dir: Path | None = None, output_dir: Path | None = None) -> None:
        self._jobs_dir = jobs_dir or JOBS_DIR
        self._output_dir = output_dir or OUTPUT_DIR
        self._jobs_dir.mkdir(parents=True, exist_ok=True)
        self._output_dir.mkdir(parents=True, exist_ok=True)

    @property
    def jobs_dir(self) -> Path:
        return self._jobs_dir

    @property
    def output_dir(self) -> Path:
        return self._output_dir

    def job_dir(self, job_id: str) -> Path:
        return self._jobs_dir / job_id

    def _job_json_path(self, job_id: str) -> Path:
        return self.job_dir(job_id) / "job.json"

    def work_dir(self, job_id: str) -> Path:
        return self.job_dir(job_id) / "work"

    def pages_dir(self, job_id: str) -> Path:
        return self.job_dir(job_id) / "pages"

    def job_output_dir(self, job_id: str, book_title: str) -> Path:
        safe = sanitize_filename(book_title, fallback=job_id)
        return self._output_dir / f"{safe}_{job_id[:6]}"

    def load_all(self) -> list[MangaJob]:
        if not self._jobs_dir.exists():
            return []
        jobs: list[MangaJob] = []
        for jfile in self._jobs_dir.glob("*/job.json"):
            try:
                state = JobState.model_validate_json(jfile.read_text(encoding="utf-8"))
                job = MangaJob.from_state(state)
                if job.recover_from_restart():
                    self.save(job)
                jobs.append(job)
            except Exception:
                continue
        return jobs

    def save(self, job: MangaJob) -> None:
        jdir = self.job_dir(job.job_id)
        jdir.mkdir(parents=True, exist_ok=True)
        tmp = self._job_json_path(job.job_id).with_suffix(".tmp")
        tmp.write_text(job.to_state().model_dump_json(indent=2), encoding="utf-8")
        tmp.replace(self._job_json_path(job.job_id))

    def prepare_clean_output_dir(
        self,
        job_id: str,
        book_title: str,
        previous_title: Optional[str] = None,
    ) -> Path:
        if previous_title and previous_title != book_title:
            old_out = self.job_output_dir(job_id, previous_title)
            if old_out.exists():
                shutil.rmtree(old_out, ignore_errors=True)
        out_dir = self.job_output_dir(job_id, book_title)
        if out_dir.exists():
            shutil.rmtree(out_dir, ignore_errors=True)
        out_dir.mkdir(parents=True, exist_ok=True)
        return out_dir

    def cleanup_scratch(self, job_id: str, cleanup_upload_dir: Path | None = None) -> None:
        shutil.rmtree(self.work_dir(job_id), ignore_errors=True)
        if cleanup_upload_dir and cleanup_upload_dir.exists():
            shutil.rmtree(cleanup_upload_dir, ignore_errors=True)

    def delete(self, job_id: str, book_title: Optional[str] = None) -> None:
        if book_title:
            out_dir = self.job_output_dir(job_id, book_title)
            shutil.rmtree(out_dir, ignore_errors=True)
        shutil.rmtree(self.job_dir(job_id), ignore_errors=True)
