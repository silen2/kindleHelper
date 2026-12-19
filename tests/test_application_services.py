from __future__ import annotations

import time
from pathlib import Path
from typing import Callable, Optional

import pytest

from kindle_helper.application.delivery_service import DeliveryApplicationService
from kindle_helper.application.dto import (
    BatchCreateCommand,
    CreateJobCommand,
    RepackJobCommand,
    SendJobCommand,
    SetCustomCoverCommand,
)
from kindle_helper.application.job_service import MangaJobApplicationService
from kindle_helper.application.system_service import SystemApplicationService
from kindle_helper.domain.entities.manga_job import MangaJob
from kindle_helper.domain.exceptions import MailDeliveryError
from kindle_helper.domain.value_objects import (
    CleanReport,
    DeviceProfile,
    ExtractedImage,
    PageItem,
    PreflightItem,
    PreflightReport,
    ProcessOptions,
    SmtpConfigPublic,
    SmtpConfigUpdate,
    VolumeArtifact,
)


class InMemoryConfigRepo:
    def __init__(self) -> None:
        self.cfg = SmtpConfigPublic(
            provider="qq",
            smtp_host="smtp.qq.com",
            smtp_port=465,
            use_ssl=True,
            sender_email="u@qq.com",
            kindle_email="u@kindle.com",
            has_auth_code=True,
            auth_code_hint="ab••••ef",
            send_interval_sec=1.0,
        )
        self.secret = "abcdef1234567890"
        self.opts = ProcessOptions()

    def get_smtp_secret(self) -> tuple[SmtpConfigPublic, str]:
        return self.cfg, self.secret

    def get_smtp_public(self) -> SmtpConfigPublic:
        return self.cfg

    def update_smtp(self, update: SmtpConfigUpdate) -> SmtpConfigPublic:
        if update.clear_auth_code:
            self.secret = ""
        elif update.auth_code:
            self.secret = update.auth_code
        self.cfg = SmtpConfigPublic(
            provider=update.provider,
            smtp_host=update.smtp_host,
            smtp_port=update.smtp_port,
            use_ssl=update.use_ssl,
            sender_email=update.sender_email.strip().lower(),
            kindle_email=update.kindle_email.strip().lower(),
            has_auth_code=bool(self.secret),
            auth_code_hint="ok" if self.secret else "",
            send_interval_sec=update.send_interval_sec,
        )
        return self.cfg

    def get_default_options(self) -> ProcessOptions:
        return self.opts

    def update_default_options(self, options: ProcessOptions) -> ProcessOptions:
        self.opts = options
        return options


class InMemoryJobRepo:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.saved: dict[str, MangaJob] = {}
        self.deleted: list[str] = []

    @property
    def output_dir(self) -> Path:
        return self.root / "output"

    def load_all(self) -> list[MangaJob]:
        return [MangaJob.from_state(j.to_state()) for j in self.saved.values()]

    def save(self, job: MangaJob) -> None:
        self.saved[job.job_id] = MangaJob.from_state(job.to_state())

    def delete(self, job_id: str, book_title: str | None = None) -> None:
        self.saved.pop(job_id, None)
        self.deleted.append(job_id)

    def job_dir(self, job_id: str) -> Path:
        return self.root / "jobs" / job_id

    def work_dir(self, job_id: str) -> Path:
        return self.job_dir(job_id) / "work"

    def pages_dir(self, job_id: str) -> Path:
        p = self.job_dir(job_id) / "pages"
        p.mkdir(parents=True, exist_ok=True)
        return p

    def job_output_dir(self, job_id: str, book_title: str) -> Path:
        return self.output_dir / f"{book_title}_{job_id[:6]}"

    def prepare_clean_output_dir(
        self,
        job_id: str,
        book_title: str,
        previous_title: str | None = None,
    ) -> Path:
        out = self.job_output_dir(job_id, book_title)
        out.mkdir(parents=True, exist_ok=True)
        return out

    def cleanup_scratch(self, job_id: str, cleanup_upload_dir: Path | None = None) -> None:
        pass


class FakeIngestor:
    def detect_file_type(self, path: Path) -> str:
        return "image" if path.suffix.lower() in {".png", ".jpg"} else "zip"

    def ingest_inputs(
        self,
        input_paths: list[Path],
        work_dir: Path,
        pdf_dpi: int = 260,
        progress_cb: Optional[Callable[[str], None]] = None,
    ) -> tuple[list[ExtractedImage], CleanReport]:
        if progress_cb:
            progress_cb("fake ingest")
        extracted = [
            ExtractedImage(file_path=p, logical_path=f"{i:02d}_{p.name}")
            for i, p in enumerate(input_paths, start=1)
        ]
        return extracted, CleanReport(input_files=[p.name for p in input_paths], extracted_raw_images=len(extracted))


class FakeOptimizer:
    def optimize_pages(
        self,
        extracted: list[ExtractedImage],
        pages_dir: Path,
        options: ProcessOptions,
        progress_cb: Optional[Callable[[int, int, str], None]] = None,
    ) -> tuple[list[PageItem], list[str]]:
        pages: list[PageItem] = []
        for idx, item in enumerate(extracted, start=1):
            fname = f"p{idx:05d}.jpg"
            (pages_dir / fname).write_bytes(b"fake-jpg")
            pages.append(
                PageItem(
                    index=idx,
                    page_id=f"p{idx:05d}",
                    source_name=item.logical_path,
                    filename=fname,
                    width=1072,
                    height=1448,
                    size_bytes=50_000,
                    included=True,
                )
            )
        return pages, []

    def save_custom_cover(self, src_image_path: Path, dest_file: Path, profile: DeviceProfile) -> tuple[int, int, int]:
        dest_file.write_bytes(b"fake-cover")
        return 864, 1152, 10

    def autofit_pages(
        self,
        pages: list[PageItem],
        pages_dir: Path,
        target_mb: float,
        progress_cb: Optional[Callable[[str], None]] = None,
    ) -> Optional[str]:
        return None


class FakePackager:
    def build_volumes(
        self,
        book_title: str,
        author: str,
        pages: list[PageItem],
        pages_dir: Path,
        out_dir: Path,
        options: ProcessOptions,
    ) -> list[VolumeArtifact]:
        active = [p for p in pages if p.included]
        ext = ".pdf" if options.output_format == "pdf" else ".epub"
        out_file = out_dir / f"{book_title}{ext}"
        out_file.write_bytes(b"PK\x03\x04fake-book")
        return [
            VolumeArtifact(
                volume_index=1,
                total_volumes=1,
                title=book_title,
                filename=out_file.name,
                file_path=str(out_file),
                size_bytes=out_file.stat().st_size,
                page_count=len(active),
                send_status="pending",
            )
        ]

    def build_connectivity_test_book(self, out_path: Path, profile: DeviceProfile | None = None) -> Path:
        out_path.write_bytes(b"PK\x03\x04test-book")
        return out_path


class FakeMailGateway:
    def __init__(self, fail_message: str = "") -> None:
        self.fail_message = fail_message
        self.sent: list[tuple[Path, str]] = []

    def validate_config(self, config: SmtpConfigPublic, auth_code: str, require_kindle: bool = True) -> None:
        if not auth_code:
            raise MailDeliveryError("请先填写授权码")

    def test_connection(self, config: SmtpConfigPublic, auth_code: str) -> str:
        self.validate_config(config, auth_code, require_kindle=False)
        return "OK"

    def send_book(
        self,
        config: SmtpConfigPublic,
        auth_code: str,
        book_path: Path,
        subject: Optional[str] = None,
        max_retries: int = 2,
        status_cb: Optional[Callable[[str], None]] = None,
    ) -> None:
        if self.fail_message:
            raise MailDeliveryError(self.fail_message)
        self.sent.append((book_path, subject or ""))


class FakePreflightChecker:
    def check_app_dir_writable(self, app_dir: Path | None = None) -> tuple[bool, str]:
        return True, str(app_dir or Path("."))

    def run_checks(self, config_repo, check_network: bool = True, app_dir: Path | None = None) -> PreflightReport:
        return PreflightReport(
            overall="ok",
            is_frozen_exe=False,
            python_version="3.13",
            os_info="Windows",
            app_dir=".",
            checked_at="12:00:00",
            items=[PreflightItem(id="runtime", name="runtime", status="ok", summary="ok")],
        )


def _wait_for_status(svc: MangaJobApplicationService, job_id: str, targets: set[str]) -> object:
    for _ in range(100):
        st = svc.get_job(job_id)
        if st and st.status in targets:
            return st
        time.sleep(0.02)
    raise AssertionError(f"Job {job_id} did not reach {targets}")


def test_job_application_service_in_memory_use_cases(tmp_path: Path):
    cfg = InMemoryConfigRepo()
    repo = InMemoryJobRepo(tmp_path)
    gw = FakeMailGateway()
    svc = MangaJobApplicationService(
        config_repo=cfg,
        job_repo=repo,
        ingestor=FakeIngestor(),
        optimizer=FakeOptimizer(),
        packager=FakePackager(),
        mail_gateway=gw,
    )
    try:
        p1 = tmp_path / "01.png"
        p2 = tmp_path / "02.png"
        z1 = tmp_path / "vol1.zip"
        for p in (p1, p2, z1):
            p.write_bytes(b"data")

        # Separate batch mode splits standalone zip from merged loose images
        batch = svc.create_batch_from_paths(
            BatchCreateCommand(paths=[z1, p1, p2], book_title="散图合集", batch_mode="separate")
        )
        assert len(batch) == 2
        j_imgs = next(j for j in batch if j.book_title == "散图合集")
        ready = _wait_for_status(svc, j_imgs.job_id, {"ready", "failed"})
        assert ready.status == "ready"
        assert len(ready.pages) == 2

        # Promote page 2 as cover + rename
        repacked = svc.repack_from_command(
            RepackJobCommand(job_id=j_imgs.job_id, cover_page_id="p00002", book_title="改名书")
        )
        assert repacked.pages[0].page_id == "p00002"
        assert repacked.book_title == "改名书"

        # Set custom cover
        cov_src = tmp_path / "new_cover.png"
        cov_src.write_bytes(b"img")
        with_cov = svc.set_custom_cover_from_command(
            SetCustomCoverCommand(job_id=j_imgs.job_id, image_path=cov_src, source_name="new_cover.png")
        )
        assert with_cov.pages[0].page_id.startswith("cover_")
        assert len(with_cov.pages) == 3

        # Send via fake gateway
        svc.start_send_from_command(SendJobCommand(job_id=j_imgs.job_id))
        done = _wait_for_status(svc, j_imgs.job_id, {"completed", "failed"})
        assert done.status == "completed"
        assert len(gw.sent) == 1

        # Delete job
        svc.delete_job(j_imgs.job_id)
        assert svc.get_job(j_imgs.job_id) is None
        assert j_imgs.job_id in repo.deleted
    finally:
        svc.shutdown()


def test_delivery_and_system_application_services(tmp_path: Path):
    cfg = InMemoryConfigRepo()
    gw = FakeMailGateway()
    delivery = DeliveryApplicationService(config_repo=cfg, packager=FakePackager(), mail_gateway=gw)
    system = SystemApplicationService(
        config_repo=cfg,
        preflight_checker=FakePreflightChecker(),
        output_dir=tmp_path / "out",
    )

    assert delivery.test_smtp_login() == "OK"
    msg = delivery.send_connectivity_test_book()
    assert "KindleHelper_Test.epub" in msg
    assert len(gw.sent) == 1

    cfg.secret = ""
    with pytest.raises(MailDeliveryError):
        delivery.test_smtp_login()

    meta = system.get_meta()
    assert meta["output_dir"] == str(tmp_path / "out")
    assert any(p["id"] == "kpw3" for p in meta["device_profiles"])
    pf = system.run_preflight(check_network=False)
    assert pf.overall == "ok"


def test_send_aborts_immediately_on_smtp_auth_error(tmp_path: Path):
    cfg = InMemoryConfigRepo()
    repo = InMemoryJobRepo(tmp_path)
    gw = FakeMailGateway(fail_message="邮箱认证失败（535）：授权码错误")
    svc = MangaJobApplicationService(
        config_repo=cfg,
        job_repo=repo,
        ingestor=FakeIngestor(),
        optimizer=FakeOptimizer(),
        packager=FakePackager(),
        mail_gateway=gw,
    )
    try:
        img = tmp_path / "01.png"
        img.write_bytes(b"img")
        created = svc.create_job_from_command(CreateJobCommand(input_paths=[img], book_title="认证失败测试"))
        ready = _wait_for_status(svc, created.job_id, {"ready", "failed"})
        assert ready.status == "ready"

        svc.start_send_from_command(SendJobCommand(job_id=created.job_id))
        # Wait until status returns from 'sending' back to 'ready' with error recorded
        res = None
        for _ in range(100):
            st = svc.get_job(created.job_id)
            if st and st.status == "ready" and st.error:
                res = st
                break
            time.sleep(0.02)
        assert res is not None
        assert "535" in res.error
        assert res.volumes[0].send_status == "failed"
    finally:
        svc.shutdown()
