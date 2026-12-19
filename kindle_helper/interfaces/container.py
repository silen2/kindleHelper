from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from ..application.delivery_service import DeliveryApplicationService
from ..application.job_service import MangaJobApplicationService
from ..application.system_service import SystemApplicationService
from ..domain.ports.book_packager import BookPackager
from ..domain.ports.config_repository import ConfigRepository
from ..domain.ports.content_ingestor import ContentIngestor
from ..domain.ports.image_optimizer import ImageOptimizer
from ..domain.ports.job_repository import JobRepository
from ..domain.ports.mail_gateway import MailGateway
from ..domain.ports.preflight_checker import PreflightChecker
from ..domain.value_objects import SmtpConfigPublic
from ..infrastructure.delivery.smtp_mail_gateway import SmtpMailGateway, validate_smtp_inputs
from ..infrastructure.media.archive_pdf_ingestor import ArchivePdfIngestor
from ..infrastructure.media.epub_pdf_packager import EpubPdfPackager
from ..infrastructure.media.pillow_image_optimizer import PillowImageOptimizer
from ..infrastructure.persistence.fs_job_repo import FileSystemJobRepository
from ..infrastructure.persistence.json_config_repo import JsonConfigRepository
from ..infrastructure.system.preflight_adapter import WindowsPreflightChecker


class _CallableMailGatewayAdapter:
    """Adapter allowing legacy `sender_fn` callables in tests to satisfy MailGateway."""

    def __init__(self, sender_fn: Callable[..., None], delegate: MailGateway | None = None) -> None:
        self._sender_fn = sender_fn
        self._delegate = delegate or SmtpMailGateway()

    def validate_config(self, config: SmtpConfigPublic, auth_code: str, require_kindle: bool = True) -> None:
        validate_smtp_inputs(config, auth_code, require_kindle=require_kindle)

    def test_connection(self, config: SmtpConfigPublic, auth_code: str) -> str:
        return self._delegate.test_connection(config, auth_code)

    def send_book(
        self,
        config: SmtpConfigPublic,
        auth_code: str,
        book_path: Path,
        subject: Optional[str] = None,
        max_retries: int = 2,
        status_cb: Optional[Callable[[str], None]] = None,
    ) -> None:
        self._sender_fn(
            config=config,
            auth_code=auth_code,
            epub_path=book_path,
            subject=subject,
            max_retries=max_retries,
            status_cb=status_cb,
        )


@dataclass
class AppContainer:
    """DDD Composition Root wiring concrete Infrastructure adapters into Application Services."""

    config_repo: ConfigRepository
    job_repo: JobRepository
    ingestor: ContentIngestor
    optimizer: ImageOptimizer
    packager: BookPackager
    mail_gateway: MailGateway
    preflight_checker: PreflightChecker
    job_service: MangaJobApplicationService
    delivery_service: DeliveryApplicationService
    system_service: SystemApplicationService

    @classmethod
    def build(
        cls,
        *,
        config_repo: Optional[ConfigRepository] = None,
        job_repo: Optional[JobRepository] = None,
        ingestor: Optional[ContentIngestor] = None,
        optimizer: Optional[ImageOptimizer] = None,
        packager: Optional[BookPackager] = None,
        mail_gateway: Optional[MailGateway] = None,
        preflight_checker: Optional[PreflightChecker] = None,
        job_service: Optional[MangaJobApplicationService] = None,
        jobs_dir: Optional[Path] = None,
        output_dir: Optional[Path] = None,
        config_path: Optional[Path] = None,
        sender_fn: Optional[Callable[..., None]] = None,
    ) -> AppContainer:
        cfg_repo = config_repo or JsonConfigRepository(config_path=config_path)
        j_repo = job_repo or FileSystemJobRepository(jobs_dir=jobs_dir, output_dir=output_dir)
        ing = ingestor or ArchivePdfIngestor()
        opt = optimizer or PillowImageOptimizer()
        pkg = packager or EpubPdfPackager()
        if mail_gateway is not None:
            gw: MailGateway = mail_gateway
        elif sender_fn is not None:
            gw = _CallableMailGatewayAdapter(sender_fn)
        else:
            gw = SmtpMailGateway()
        pf = preflight_checker or WindowsPreflightChecker()

        j_svc = job_service or MangaJobApplicationService(
            config_repo=cfg_repo,
            job_repo=j_repo,
            ingestor=ing,
            optimizer=opt,
            packager=pkg,
            mail_gateway=gw,
        )
        d_svc = DeliveryApplicationService(
            config_repo=cfg_repo,
            packager=pkg,
            mail_gateway=gw,
        )
        s_svc = SystemApplicationService(
            config_repo=cfg_repo,
            preflight_checker=pf,
            output_dir=j_svc.output_dir,
        )
        return cls(
            config_repo=cfg_repo,
            job_repo=j_repo,
            ingestor=ing,
            optimizer=opt,
            packager=pkg,
            mail_gateway=gw,
            preflight_checker=pf,
            job_service=j_svc,
            delivery_service=d_svc,
            system_service=s_svc,
        )
