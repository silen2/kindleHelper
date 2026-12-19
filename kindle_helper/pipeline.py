"""Backward-compatible facade wrapping MangaJobApplicationService via AppContainer."""
from __future__ import annotations

from pathlib import Path
from typing import Callable, Optional

from .application.job_service import MangaJobApplicationService
from .domain.ports.config_repository import ConfigRepository
from .domain.services.book_naming import infer_book_title
from .infrastructure.delivery.smtp_mail_gateway import SmtpMailGateway
from .infrastructure.media.archive_pdf_ingestor import ArchivePdfIngestor
from .infrastructure.media.epub_pdf_packager import EpubPdfPackager
from .infrastructure.media.pillow_image_optimizer import PillowImageOptimizer
from .infrastructure.persistence.fs_job_repo import FileSystemJobRepository
from .interfaces.container import _CallableMailGatewayAdapter


class JobManager(MangaJobApplicationService):
    """Legacy-signature facade around MangaJobApplicationService."""

    def __init__(
        self,
        config_store: ConfigRepository,
        jobs_dir: Path | None = None,
        output_dir: Path | None = None,
        sender_fn: Optional[Callable[..., None]] = None,
    ) -> None:
        job_repo = FileSystemJobRepository(jobs_dir=jobs_dir, output_dir=output_dir)
        mail_gw = _CallableMailGatewayAdapter(sender_fn) if sender_fn is not None else SmtpMailGateway()
        super().__init__(
            config_repo=config_store,
            job_repo=job_repo,
            ingestor=ArchivePdfIngestor(),
            optimizer=PillowImageOptimizer(),
            packager=EpubPdfPackager(),
            mail_gateway=mail_gw,
        )


__all__ = ["JobManager", "MangaJobApplicationService", "infer_book_title"]
