from __future__ import annotations

import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable, Optional

from ..domain.entities.manga_job import MangaJob
from ..domain.exceptions import EntityNotFoundError, InvalidJobStateError
from ..domain.ports.book_packager import BookPackager
from ..domain.ports.config_repository import ConfigRepository
from ..domain.ports.content_ingestor import ContentIngestor
from ..domain.ports.image_optimizer import ImageOptimizer
from ..domain.ports.job_repository import JobRepository
from ..domain.ports.mail_gateway import MailGateway
from ..domain.services.book_naming import infer_book_title
from ..domain.value_objects import JobState, PageItem, ProcessOptions
from .dto import (
    BatchCreateCommand,
    CreateJobCommand,
    RepackJobCommand,
    SendJobCommand,
    SetCustomCoverCommand,
)


class MangaJobApplicationService:
    """Application Service orchestrating manga ingest -> optimize -> package -> repack -> send use cases.

    Depends strictly on Domain entities, domain services, and abstract Ports (zero infrastructure coupling).
    """

    def __init__(
        self,
        config_repo: ConfigRepository,
        job_repo: JobRepository,
        ingestor: ContentIngestor,
        optimizer: ImageOptimizer,
        packager: BookPackager,
        mail_gateway: MailGateway,
        max_workers: int = 2,
    ) -> None:
        self._config_repo = config_repo
        self._job_repo = job_repo
        self._ingestor = ingestor
        self._optimizer = optimizer
        self._packager = packager
        self._mail_gateway = mail_gateway

        self._lock = threading.RLock()
        self._jobs: dict[str, MangaJob] = {}
        self._executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="kindle-job")
        self._reload_from_repository()

    @property
    def output_dir(self) -> Path:
        return self._job_repo.output_dir

    def pages_dir(self, job_id: str) -> Path:
        return self._job_repo.pages_dir(job_id)

    def job_output_dir(self, job_id: str, book_title: str) -> Path:
        return self._job_repo.job_output_dir(job_id, book_title)

    def _reload_from_repository(self) -> None:
        for job in self._job_repo.load_all():
            self._jobs[job.job_id] = job

    def _mutate_and_save(self, job_id: str, mutator: Callable[[MangaJob], None]) -> JobState:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                raise EntityNotFoundError("任务不存在")
            mutator(job)
            self._job_repo.save(job)
            return job.to_state()

    def list_jobs(self) -> list[JobState]:
        with self._lock:
            return [
                j.to_state()
                for j in sorted(self._jobs.values(), key=lambda item: item.created_at, reverse=True)
            ]

    def get_job(self, job_id: str) -> Optional[JobState]:
        with self._lock:
            job = self._jobs.get(job_id)
            return job.to_state() if job is not None else None

    def create_job_from_command(self, cmd: CreateJobCommand) -> JobState:
        opts = cmd.options or self._config_repo.get_default_options()
        title = (cmd.book_title or "").strip() or infer_book_title(cmd.input_paths)
        job = MangaJob.create(
            book_title=title,
            input_filenames=[p.name for p in cmd.input_paths],
            options=opts,
            author=cmd.author,
        )
        with self._lock:
            self._jobs[job.job_id] = job
            self._job_repo.save(job)

        self._executor.submit(
            self._execute_clean_and_pack,
            job.job_id,
            list(cmd.input_paths),
            cmd.cleanup_upload_dir,
        )
        return job.to_state()

    def create_batch_from_paths(self, cmd: BatchCreateCommand) -> list[JobState]:
        self._config_repo.update_default_options(cmd.options)
        created: list[JobState] = []
        if cmd.batch_mode == "separate" and len(cmd.paths) > 1:
            loose_images: list[Path] = []
            standalone_items: list[Path] = []
            for p in cmd.paths:
                if p.is_file() and self._ingestor.detect_file_type(p) == "image":
                    loose_images.append(p)
                else:
                    standalone_items.append(p)
            for item in standalone_items:
                created.append(
                    self.create_job_from_command(
                        CreateJobCommand(
                            input_paths=[item],
                            book_title=None,
                            author=cmd.author,
                            options=cmd.options,
                        )
                    )
                )
            if loose_images:
                created.append(
                    self.create_job_from_command(
                        CreateJobCommand(
                            input_paths=loose_images,
                            book_title=cmd.book_title,
                            author=cmd.author,
                            options=cmd.options,
                        )
                    )
                )
        else:
            created.append(
                self.create_job_from_command(
                    CreateJobCommand(
                        input_paths=cmd.paths,
                        book_title=cmd.book_title,
                        author=cmd.author,
                        options=cmd.options,
                    )
                )
            )
        return created

    def _execute_clean_and_pack(
        self,
        job_id: str,
        input_paths: list[Path],
        cleanup_upload_dir: Optional[Path] = None,
    ) -> None:
        work_dir = self._job_repo.work_dir(job_id)
        pdir = self._job_repo.pages_dir(job_id)
        try:
            snapshot = self.get_job(job_id)
            if snapshot is None:
                return
            opts = snapshot.options

            # Stage 1: Ingest & Clean
            self._mutate_and_save(job_id, lambda j: j.mark_ingesting(5, "正在识别文件类型并解包清洗..."))
            extracted, report = self._ingestor.ingest_inputs(
                input_paths=input_paths,
                work_dir=work_dir,
                pdf_dpi=opts.pdf_dpi,
                progress_cb=lambda msg: self._mutate_and_save(job_id, lambda j: j.mark_ingesting(15, msg)),
            )
            if not extracted:
                raise RuntimeError("未从导入文件中提取到任何有效漫画图片（可能全为非图片、空文件或加密文件）。")

            # Stage 2: Optimize images for target Kindle profile
            self._mutate_and_save(
                job_id,
                lambda j: j.mark_optimizing(25, f"已提取 {len(extracted)} 张源图，开始 KPW3 画面瘦身...", report=report),
            )
            pages, extra_corrupted = self._optimizer.optimize_pages(
                extracted=extracted,
                pages_dir=pdir,
                options=opts,
                progress_cb=lambda done, total, msg: self._mutate_and_save(
                    job_id,
                    lambda j: j.mark_optimizing(25 + int((done / max(total, 1)) * 55), msg),
                ),
            )
            report.corrupted_files.extend(extra_corrupted)
            report.final_page_count = len(pages)
            report.cleaned_total_bytes = sum(p.size_bytes for p in pages)
            if not pages:
                raise RuntimeError("源图均无法解码，没有生成可用的漫画页面。")

            # Stage 2.5: Single-book adaptive auto-fit for email delivery
            if opts.split_mode == "single_autofit":
                fit_note = self._optimizer.autofit_pages(
                    pages=pages,
                    pages_dir=pdir,
                    target_mb=opts.auto_fit_mb,
                    progress_cb=lambda m: self._mutate_and_save(job_id, lambda j: j.update_stage_message(m, 82)),
                )
                if fit_note:
                    report.warnings.append(fit_note)
                    report.cleaned_total_bytes = sum(p.size_bytes for p in pages)

            # Stage 3: Package into EPUB / PDF volume(s)
            pack_desc = "正在打包完整单本..." if opts.split_mode != "split" else "正在打包并按上限智能分卷..."
            self._mutate_and_save(job_id, lambda j: j.mark_packaging(pages, report, pack_desc))

            out_dir = self._job_repo.prepare_clean_output_dir(job_id, snapshot.book_title)
            volumes = self._packager.build_volumes(
                book_title=snapshot.book_title,
                author=snapshot.author,
                pages=pages,
                pages_dir=pdir,
                out_dir=out_dir,
                options=opts,
            )
            report.output_total_bytes = sum(v.size_bytes for v in volumes)
            self._mutate_and_save(job_id, lambda j: j.mark_ready(pages, volumes, report))

            if opts.auto_send:
                self._execute_send_volumes(job_id, volume_indices=None)
        except Exception as exc:
            try:
                self._mutate_and_save(job_id, lambda j: j.mark_failed(str(exc)))
            except EntityNotFoundError:
                pass
        finally:
            self._job_repo.cleanup_scratch(job_id, cleanup_upload_dir=cleanup_upload_dir)

    def repack_from_command(self, cmd: RepackJobCommand) -> JobState:
        with self._lock:
            job = self._jobs.get(cmd.job_id)
            if job is None:
                raise EntityNotFoundError("任务不存在")
            previous_title = job.book_title
            author = job.author
            new_title, new_opts, new_pages = job.prepare_repack(
                included_page_ids=cmd.included_page_ids,
                book_title=cmd.book_title,
                reading_direction=cmd.reading_direction,
                max_volume_mb=cmd.max_volume_mb,
                output_format=cmd.output_format,
                split_mode=cmd.split_mode,
                cover_page_id=cmd.cover_page_id,
            )

        pdir = self._job_repo.pages_dir(cmd.job_id)
        if not pdir.exists():
            raise InvalidJobStateError("页面缓存目录已不存在，无法重新打包")

        fit_note: Optional[str] = None
        if new_opts.split_mode == "single_autofit":
            fit_note = self._optimizer.autofit_pages(
                pages=new_pages,
                pages_dir=pdir,
                target_mb=new_opts.auto_fit_mb,
            )

        out_dir = self._job_repo.prepare_clean_output_dir(cmd.job_id, new_title, previous_title=previous_title)
        volumes = self._packager.build_volumes(
            book_title=new_title,
            author=author,
            pages=new_pages,
            pages_dir=pdir,
            out_dir=out_dir,
            options=new_opts,
        )
        return self._mutate_and_save(
            cmd.job_id,
            lambda j: j.commit_repack(new_title, new_opts, new_pages, volumes, fit_note=fit_note),
        )

    def set_custom_cover_from_command(self, cmd: SetCustomCoverCommand) -> JobState:
        with self._lock:
            job = self._jobs.get(cmd.job_id)
            if job is None:
                raise EntityNotFoundError("任务不存在")
            job.assert_mutable("更换封面")
            profile = job.options.resolved_profile()

        pdir = self._job_repo.pages_dir(cmd.job_id)
        cover_id = f"cover_{uuid.uuid4().hex[:6]}"
        cover_filename = f"{cover_id}.jpg"
        cover_file = pdir / cover_filename
        width, height, size_bytes = self._optimizer.save_custom_cover(
            src_image_path=cmd.image_path,
            dest_file=cover_file,
            profile=profile,
        )
        new_cover = PageItem(
            index=1,
            page_id=cover_id,
            source_name=cmd.source_name or cover_filename,
            filename=cover_filename,
            width=width,
            height=height,
            size_bytes=size_bytes,
            included=True,
            note="自定义封面",
        )

        replaced_filename: list[Optional[str]] = [None]
        self._mutate_and_save(
            cmd.job_id,
            lambda j: replaced_filename.__setitem__(0, j.apply_custom_cover(new_cover)),
        )
        if replaced_filename[0]:
            (pdir / replaced_filename[0]).unlink(missing_ok=True)

        return self.repack_from_command(RepackJobCommand(job_id=cmd.job_id))

    def start_send_from_command(self, cmd: SendJobCommand) -> JobState:
        cfg, auth_code = self._config_repo.get_smtp_secret()
        self._mail_gateway.validate_config(cfg, auth_code, require_kindle=True)
        updated = self._mutate_and_save(cmd.job_id, lambda j: j.begin_send())
        self._executor.submit(self._execute_send_volumes, cmd.job_id, cmd.volume_indices)
        return updated

    def _execute_send_volumes(self, job_id: str, volume_indices: Optional[list[int]] = None) -> None:
        config, auth_code = self._config_repo.get_smtp_secret()
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return
            to_send = job.select_volumes_to_send(volume_indices)

        any_failed = False
        first_error = ""

        try:
            for pos, vol in enumerate(to_send):
                vol_idx = vol.volume_index
                self._mutate_and_save(job_id, lambda j, idx=vol_idx, title=vol.title: j.mark_volume_sending(idx, title))

                try:
                    self._mail_gateway.send_book(
                        config=config,
                        auth_code=auth_code,
                        book_path=Path(vol.file_path),
                        subject=f"KindleHelper: {vol.title}",
                        status_cb=lambda m: self._mutate_and_save(job_id, lambda j: j.update_stage_message(m)),
                    )
                    self._mutate_and_save(job_id, lambda j, idx=vol_idx: j.mark_volume_sent(idx))
                except EntityNotFoundError:
                    return
                except Exception as exc:
                    any_failed = True
                    err_text = str(exc)
                    if not first_error:
                        first_error = err_text
                    self._mutate_and_save(job_id, lambda j, idx=vol_idx, err=err_text: j.mark_volume_failed(idx, err))
                    if any(k in err_text for k in ("535", "授权码", "请先填写")):
                        break

                if pos < len(to_send) - 1 and config.send_interval_sec > 0:
                    wait_s = config.send_interval_sec
                    self._mutate_and_save(
                        job_id,
                        lambda j, w=wait_s: j.update_stage_message(f"防限流等待 {w:.0f} 秒后推送下一卷..."),
                    )
                    time.sleep(wait_s)

            self._mutate_and_save(
                job_id,
                lambda j: j.finalize_send(config.kindle_email, any_failed=any_failed, first_error=first_error),
            )
        except EntityNotFoundError:
            # Job was deleted by user while delivery was in progress; stop cleanly without error
            return

    def delete_job(self, job_id: str) -> None:
        with self._lock:
            job = self._jobs.pop(job_id, None)
        self._job_repo.delete(job_id, book_title=job.book_title if job else None)

    def shutdown(self) -> None:
        self._executor.shutdown(wait=False)

    # ---- Backward-compatible convenience signatures matching legacy JobManager ----
    def create_job(
        self,
        input_paths: list[Path],
        book_title: Optional[str] = None,
        author: str = "KindleHelper",
        options: Optional[ProcessOptions] = None,
        cleanup_upload_dir: Optional[Path] = None,
    ) -> JobState:
        return self.create_job_from_command(
            CreateJobCommand(
                input_paths=input_paths,
                book_title=book_title,
                author=author,
                options=options,
                cleanup_upload_dir=cleanup_upload_dir,
            )
        )

    def repack_job(
        self,
        job_id: str,
        included_page_ids: Optional[list[str]] = None,
        book_title: Optional[str] = None,
        reading_direction: Optional[str] = None,
        max_volume_mb: Optional[float] = None,
        output_format: Optional[str] = None,
        split_mode: Optional[str] = None,
        cover_page_id: Optional[str] = None,
    ) -> JobState:
        return self.repack_from_command(
            RepackJobCommand(
                job_id=job_id,
                included_page_ids=included_page_ids,
                book_title=book_title,
                reading_direction=reading_direction,  # type: ignore[arg-type]
                max_volume_mb=max_volume_mb,
                output_format=output_format,  # type: ignore[arg-type]
                split_mode=split_mode,  # type: ignore[arg-type]
                cover_page_id=cover_page_id,
            )
        )

    def set_custom_cover(
        self,
        job_id: str,
        image_path: Path,
        source_name: str = "custom_cover.jpg",
    ) -> JobState:
        return self.set_custom_cover_from_command(
            SetCustomCoverCommand(job_id=job_id, image_path=image_path, source_name=source_name)
        )

    def start_send_job(self, job_id: str, volume_indices: Optional[list[int]] = None) -> JobState:
        return self.start_send_from_command(SendJobCommand(job_id=job_id, volume_indices=volume_indices))
