from __future__ import annotations

import datetime as dt
import uuid
from typing import Optional

from ..exceptions import DomainValidationError, InvalidJobStateError
from ..value_objects import (
    CleanReport,
    JobState,
    PageItem,
    ProcessOptions,
    VolumeArtifact,
)

_BUSY_STATUSES = ("queued", "ingesting", "optimizing", "packaging", "sending")
_IN_FLIGHT_BUILD_STATUSES = ("queued", "ingesting", "optimizing", "packaging")


def _now_iso() -> str:
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


class MangaJob:
    """Aggregate Root representing a comic/manga cleaning, packaging, and Kindle delivery job.

    Encapsulates all lifecycle transitions, cover management rules, volume selection,
    and crash-recovery invariants while remaining 100% serializable via `JobState`.
    """

    def __init__(self, state: JobState) -> None:
        self._state = state

    @classmethod
    def create(
        cls,
        book_title: str,
        input_filenames: list[str],
        options: ProcessOptions,
        author: str = "KindleHelper",
        job_id: Optional[str] = None,
    ) -> MangaJob:
        now = _now_iso()
        state = JobState(
            job_id=job_id or uuid.uuid4().hex[:12],
            book_title=(book_title or "").strip() or "未命名漫画",
            author=(author or "").strip() or "KindleHelper",
            status="queued",
            progress=0,
            stage_message="排队等待处理...",
            created_at=now,
            updated_at=now,
            options=options.model_copy(deep=True),
            report=CleanReport(input_files=list(input_filenames)),
        )
        return cls(state)

    @classmethod
    def from_state(cls, state: JobState) -> MangaJob:
        return cls(state.model_copy(deep=True))

    def to_state(self) -> JobState:
        return self._state.model_copy(deep=True)

    @property
    def job_id(self) -> str:
        return self._state.job_id

    @property
    def book_title(self) -> str:
        return self._state.book_title

    @property
    def author(self) -> str:
        return self._state.author

    @property
    def status(self) -> str:
        return self._state.status

    @property
    def options(self) -> ProcessOptions:
        return self._state.options

    @property
    def pages(self) -> list[PageItem]:
        return self._state.pages

    @property
    def volumes(self) -> list[VolumeArtifact]:
        return self._state.volumes

    @property
    def report(self) -> CleanReport:
        return self._state.report

    @property
    def created_at(self) -> str:
        return self._state.created_at

    def _touch(self) -> None:
        self._state.updated_at = _now_iso()

    def recover_from_restart(self) -> bool:
        """Restore a consistent state for any job interrupted by a previous process exit."""
        changed = False
        if self._state.status in _IN_FLIGHT_BUILD_STATUSES:
            self._state.status = "failed"
            self._state.error = "任务在上次程序退出时中断，请重新导入。"
            changed = True
        elif self._state.status == "sending":
            self._state.status = "ready"
            for v in self._state.volumes:
                if v.send_status == "sending":
                    v.send_status = "pending"
            changed = True
        if changed:
            self._touch()
        return changed

    def assert_mutable(self, action_label: str = "修改") -> None:
        if self._state.status in _BUSY_STATUSES:
            raise InvalidJobStateError(f"任务正在执行中，请稍后再{action_label}")

    def assert_can_send(self) -> None:
        if not self._state.volumes:
            raise InvalidJobStateError("该任务还没有生成可发送的 EPUB 文件")
        if self._state.status == "sending":
            raise InvalidJobStateError("该任务正在发送中，请稍候")

    def mark_ingesting(self, progress: int, message: str) -> None:
        self._state.status = "ingesting"
        self._state.progress = max(0, min(100, progress))
        self._state.stage_message = message
        self._touch()

    def mark_optimizing(self, progress: int, message: str, report: Optional[CleanReport] = None) -> None:
        self._state.status = "optimizing"
        self._state.progress = max(0, min(100, progress))
        self._state.stage_message = message
        if report is not None:
            self._state.report = report
        self._touch()

    def update_stage_message(self, message: str, progress: Optional[int] = None) -> None:
        self._state.stage_message = message
        if progress is not None:
            self._state.progress = max(0, min(100, progress))
        self._touch()

    def mark_packaging(self, pages: list[PageItem], report: CleanReport, message: str) -> None:
        self._state.status = "packaging"
        self._state.progress = 86
        self._state.stage_message = message
        self._state.pages = pages
        self._state.report = report
        self._touch()

    def mark_ready(
        self,
        pages: list[PageItem],
        volumes: list[VolumeArtifact],
        report: CleanReport,
    ) -> None:
        self._state.status = "ready"
        self._state.progress = 100
        self._state.error = ""
        self._state.pages = pages
        self._state.volumes = volumes
        self._state.report = report
        fmt_label = "PDF" if self._state.options.output_format == "pdf" else "EPUB"
        self._state.stage_message = (
            f"清洗打包完成：共 {len(pages)} 页，生成 {len(volumes)} 卷 {fmt_label}（可预览删页或一键推送）"
        )
        self._touch()

    def mark_failed(self, error_message: str) -> None:
        self._state.status = "failed"
        self._state.error = error_message
        self._state.stage_message = f"处理失败：{error_message}"
        self._touch()

    def prepare_repack(
        self,
        included_page_ids: Optional[list[str]] = None,
        book_title: Optional[str] = None,
        reading_direction: Optional[str] = None,
        max_volume_mb: Optional[float] = None,
        output_format: Optional[str] = None,
        split_mode: Optional[str] = None,
        cover_page_id: Optional[str] = None,
    ) -> tuple[str, ProcessOptions, list[PageItem]]:
        """Validate and compute updated title, options, and page ordering for a repack."""
        self.assert_mutable("重新打包")

        new_title = (book_title or "").strip() or self._state.book_title
        new_opts = self._state.options.model_copy(deep=True)
        if reading_direction in ("rtl", "ltr"):
            new_opts.reading_direction = reading_direction
        if output_format in ("epub", "pdf"):
            new_opts.output_format = output_format
        if split_mode in ("single_autofit", "single_keep", "split"):
            new_opts.split_mode = split_mode
        if max_volume_mb is not None:
            new_opts.max_volume_mb = max(0.0, min(200.0, float(max_volume_mb)))

        new_pages = [p.model_copy(deep=True) for p in self._state.pages]
        if included_page_ids is not None:
            keep_set = set(included_page_ids)
            for p in new_pages:
                p.included = p.page_id in keep_set

        if cover_page_id:
            target_idx = next((i for i, p in enumerate(new_pages) if p.page_id == cover_page_id), None)
            if target_idx is not None:
                chosen = new_pages.pop(target_idx)
                chosen.included = True
                new_pages.insert(0, chosen)
                for idx, p in enumerate(new_pages, start=1):
                    p.index = idx

        if not any(p.included for p in new_pages):
            raise DomainValidationError("没有可打包的有效页面（请至少保留 1 张漫画页面）")

        return new_title, new_opts, new_pages

    def commit_repack(
        self,
        book_title: str,
        options: ProcessOptions,
        pages: list[PageItem],
        volumes: list[VolumeArtifact],
        fit_note: Optional[str] = None,
    ) -> None:
        active_count = sum(1 for p in pages if p.included)
        active_bytes = sum(p.size_bytes for p in pages if p.included)
        out_bytes = sum(v.size_bytes for v in volumes)

        self._state.book_title = book_title
        self._state.options = options
        self._state.pages = pages
        self._state.volumes = volumes
        self._state.report.final_page_count = active_count
        self._state.report.cleaned_total_bytes = active_bytes
        self._state.report.output_total_bytes = out_bytes
        if fit_note and fit_note not in self._state.report.warnings:
            self._state.report.warnings.append(fit_note)
        self._state.status = "ready"
        self._state.error = ""
        self._state.stage_message = (
            f"已重新打包：{active_count} 页，完整单本（{out_bytes / 1024 / 1024:.1f} MB）"
            if len(volumes) == 1
            else f"已重新打包：{active_count} 页，共 {len(volumes)} 卷"
        )
        self._touch()

    def apply_custom_cover(self, new_cover: PageItem) -> Optional[str]:
        """Prepend a custom cover as page #1, or replace an existing custom cover (`cover_*`).

        Returns the filename of the replaced old custom cover (if any) so caller may remove it.
        """
        self.assert_mutable("更换封面")
        new_pages = [p.model_copy(deep=True) for p in self._state.pages]
        replaced_filename: Optional[str] = None
        if new_pages and new_pages[0].page_id.startswith("cover_"):
            replaced_filename = new_pages[0].filename
            new_pages[0] = new_cover
        else:
            new_pages.insert(0, new_cover)
        for idx, p in enumerate(new_pages, start=1):
            p.index = idx
        self._state.pages = new_pages
        self._touch()
        return replaced_filename

    def begin_send(self) -> None:
        self.assert_can_send()
        self._state.status = "sending"
        self._state.error = ""
        self._state.stage_message = "准备连接发件邮箱推送到 Kindle..."
        self._touch()

    def select_volumes_to_send(self, volume_indices: Optional[list[int]] = None) -> list[VolumeArtifact]:
        target_set = set(volume_indices) if volume_indices else None
        selected = [
            v.model_copy(deep=True)
            for v in self._state.volumes
            if (target_set is not None and v.volume_index in target_set)
            or (target_set is None and v.send_status in ("pending", "failed"))
        ]
        if not selected:
            selected = [v.model_copy(deep=True) for v in self._state.volumes]
        return selected

    def mark_volume_sending(self, volume_index: int, title: str) -> None:
        self._state.status = "sending"
        self._state.stage_message = f"正在推送第 {volume_index}/{len(self._state.volumes)} 卷：{title}"
        for v in self._state.volumes:
            if v.volume_index == volume_index:
                v.send_status = "sending"
                v.send_error = ""
        self._touch()

    def mark_volume_sent(self, volume_index: int) -> None:
        now = _now_iso()
        for v in self._state.volumes:
            if v.volume_index == volume_index:
                v.send_status = "sent"
                v.send_error = ""
                v.sent_at = now
        self._touch()

    def mark_volume_failed(self, volume_index: int, error_message: str) -> None:
        for v in self._state.volumes:
            if v.volume_index == volume_index:
                v.send_status = "failed"
                v.send_error = error_message
        self._touch()

    def finalize_send(self, kindle_email: str, any_failed: bool, first_error: str) -> None:
        all_sent = all(v.send_status == "sent" for v in self._state.volumes)
        if all_sent and not any_failed:
            self._state.status = "completed"
            self._state.error = ""
            self._state.stage_message = (
                f"全部 {len(self._state.volumes)} 卷已通过邮箱推送至 {kindle_email}，请打开 KPW3 Wi-Fi 同步查收"
            )
        else:
            self._state.status = "ready"
            self._state.error = first_error
            sent_cnt = sum(1 for v in self._state.volumes if v.send_status == "sent")
            self._state.stage_message = (
                f"推送部分完成（成功 {sent_cnt}/{len(self._state.volumes)} 卷），失败项可一键重试"
            )
        self._touch()
