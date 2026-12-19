from __future__ import annotations

import io
import json
import tarfile
import time
import zipfile
from pathlib import Path

import py7zr
import pymupdf
import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from kindle_helper.domain.exceptions import MailDeliveryError
from kindle_helper.domain.value_objects import JobState, ProcessOptions, SmtpConfigPublic, VolumeArtifact
from kindle_helper.infrastructure.delivery.smtp_mail_gateway import build_epub_mime_message, send_epub_file
from kindle_helper.interfaces.container import AppContainer
from kindle_helper.interfaces.http.app import create_app


def _make_img_bytes(
    w: int = 720,
    h: int = 1020,
    color: tuple[int, int, int] = (210, 180, 150),
    fmt: str = "PNG",
) -> bytes:
    im = Image.new("RGB", (w, h), color)
    draw = ImageDraw.Draw(im)
    draw.rectangle([30, 30, w - 30, h - 30], outline=(30, 30, 30), width=6)
    draw.ellipse([w // 4, h // 4, 3 * w // 4, 3 * h // 4], fill=(180, 70, 50))
    buf = io.BytesIO()
    im.save(buf, format=fmt)
    return buf.getvalue()


def _wait_job(client: TestClient, job_id: str, states: set[str]) -> dict:
    for _ in range(160):
        res = client.get(f"/api/jobs/{job_id}")
        assert res.status_code == 200
        data = res.json()
        if data["status"] in states:
            return data
        time.sleep(0.05)
    raise AssertionError(f"Timed out waiting for job {job_id} to reach {states}")


def test_full_regression_mixed_archives_cover_repack_pdf_and_delivery(tmp_path: Path):
    """End-to-end regression across ZIP/TAR.GZ/7Z/PDF, cover lifecycle, EPUB<->PDF repack, and SMTP."""
    sent_log: list[dict] = []

    def fake_send(config, auth_code, epub_path, subject=None, status_cb=None, **kwargs):
        p = Path(epub_path)
        assert p.is_file()
        # Audit actual MIME wire bytes for every single delivery
        msg = build_epub_mime_message(config.sender_email, config.kindle_email, p, subject or "KindleHelper")
        wire = msg.as_bytes()
        wire.decode("ascii")
        assert b"filename*=" not in wire
        assert f"From: {config.sender_email.lower()}".encode("ascii") in wire
        assert f"To: {config.kindle_email.lower()}".encode("ascii") in wire
        sent_log.append({"path": p.name, "size": p.stat().st_size, "subject": msg["Subject"]})

    container = AppContainer.build(
        config_path=tmp_path / "config.json",
        jobs_dir=tmp_path / "jobs",
        output_dir=tmp_path / "output",
        sender_fn=fake_send,
    )
    app = create_app(container=container)
    client = TestClient(app)

    try:
        # 1. Configure SMTP & default options
        assert client.put(
            "/api/config/smtp",
            json={
                "provider": "qq",
                "smtp_host": "smtp.qq.com",
                "smtp_port": 465,
                "use_ssl": True,
                "sender_email": "USER@QQ.COM",
                "kindle_email": "READER@KINDLE.COM",
                "auth_code": "1234567890abcdef",
                "send_interval_sec": 1.0,
            },
        ).status_code == 200
        smtp_pub = client.get("/api/config/smtp").json()
        assert smtp_pub["sender_email"] == "user@qq.com"
        assert smtp_pub["kindle_email"] == "reader@kindle.com"
        assert smtp_pub["has_auth_code"] is True

        # Connectivity test book endpoint
        td = client.post("/api/config/smtp/test-delivery")
        assert td.status_code == 200
        assert td.json()["ok"] is True
        assert sent_log[-1]["path"] == "KindleHelper_Test.epub"

        # 2. Build realistic mixed inputs on disk:
        #    (a) ZIP with wide landscape cover (must NOT be split!) + normal page + junk + corrupt
        #    (b) TAR.GZ with WebP page
        #    (c) 7Z with PNG page
        #    (d) PDF with 1 scanned page
        zip_path = tmp_path / "01_ch.zip"
        with zipfile.ZipFile(zip_path, "w") as zf:
            zf.writestr("cover.png", _make_img_bytes(1400, 900, (220, 90, 60)))  # wide cover!
            zf.writestr("02.png", _make_img_bytes(700, 1000, (190, 190, 190)))
            zf.writestr("Thumbs.db", b"junk")
            zf.writestr("broken.png", b"\x89PNG\r\n\x1a\nBAD")

        tar_path = tmp_path / "02_ch.tar.gz"
        webp_bytes = _make_img_bytes(680, 960, (150, 170, 190), fmt="WEBP")
        with tarfile.open(tar_path, "w:gz") as tf:
            ti = tarfile.TarInfo("01.webp")
            ti.size = len(webp_bytes)
            tf.addfile(ti, io.BytesIO(webp_bytes))

        sz_src = tmp_path / "sz_page.png"
        sz_src.write_bytes(_make_img_bytes(660, 940, (170, 200, 170)))
        sz_path = tmp_path / "03_ch.7z"
        with py7zr.SevenZipFile(sz_path, "w") as sz:
            sz.write(sz_src, arcname="01.png")

        pdf_path = tmp_path / "04_ch.pdf"
        doc = pymupdf.open()
        p = doc.new_page(width=400, height=560)
        p.insert_image(p.rect, stream=_make_img_bytes(400, 560, (200, 200, 180)))
        doc.save(pdf_path)
        doc.close()

        # 3. Create merged job via /api/jobs/from-paths
        res = client.post(
            "/api/jobs/from-paths",
            json={
                "paths": [str(zip_path), str(tar_path), str(sz_path), str(pdf_path)],
                "book_title": "全量回归测试漫画",
                "batch_mode": "merge",
                "options": ProcessOptions(split_mode="single_autofit").model_dump(),
            },
        )
        assert res.status_code == 200
        job_id = res.json()["jobs"][0]["job_id"]
        job = _wait_job(client, job_id, {"ready", "failed"})
        assert job["status"] == "ready", f"Job failed: {job}"
        # Wide cover stayed intact (1 page) + 4 inner pages = 5 total
        assert len(job["pages"]) == 5
        assert "封面" in job["pages"][0]["note"]
        assert any("Thumbs.db" in x for x in job["report"]["skipped_junk_files"])
        assert any("broken.png" in x for x in job["report"]["corrupted_files"])
        assert len(job["volumes"]) == 1

        # Verify generated EPUB 3.0 has full-color RGB cover + nav.xhtml + dual cover tags
        dl = client.get(f"/api/jobs/{job_id}/volumes/1/download")
        assert dl.status_code == 200
        with zipfile.ZipFile(io.BytesIO(dl.content)) as zf:
            assert zf.infolist()[0].filename == "mimetype"
            assert "OEBPS/nav.xhtml" in zf.namelist()
            opf = zf.read("OEBPS/content.opf").decode("utf-8")
            assert 'version="3.0"' in opf
            assert 'properties="cover-image"' in opf
            assert '<meta name="cover" content="cover-img"/>' in opf
            with Image.open(io.BytesIO(zf.read("OEBPS/Images/cover.jpg"))) as cov_im:
                assert cov_im.mode == "RGB"
                # Original wide cover was NOT split in half
                assert cov_im.width > cov_im.height

        # 4. Upload custom cover twice -> second replaces first and deletes old cover file from disk
        c1 = client.post(
            f"/api/jobs/{job_id}/cover",
            files=[("file", ("c1.png", _make_img_bytes(500, 700, (100, 150, 220)), "image/png"))],
        )
        assert c1.status_code == 200
        first_cover_fname = c1.json()["pages"][0]["filename"]
        assert (container.job_repo.pages_dir(job_id) / first_cover_fname).is_file()

        c2 = client.post(
            f"/api/jobs/{job_id}/cover",
            files=[("file", ("c2.png", _make_img_bytes(500, 700, (220, 150, 100)), "image/png"))],
        )
        assert c2.status_code == 200
        second_cover_fname = c2.json()["pages"][0]["filename"]
        assert second_cover_fname != first_cover_fname
        assert not (container.job_repo.pages_dir(job_id) / first_cover_fname).exists()
        assert (container.job_repo.pages_dir(job_id) / second_cover_fname).is_file()

        # 5. Repack into KPW3 300-DPI PDF + rename title (old EPUB dir cleaned up)
        old_out_dir = container.job_repo.job_output_dir(job_id, "全量回归测试漫画")
        assert old_out_dir.exists()
        rep_pdf = client.post(
            f"/api/jobs/{job_id}/repack",
            json={
                "book_title": "全量回归PDF版",
                "output_format": "pdf",
                "split_mode": "single_keep",
            },
        )
        assert rep_pdf.status_code == 200
        assert not old_out_dir.exists()
        assert rep_pdf.json()["volumes"][0]["filename"].endswith(".pdf")

        # 6. Send PDF via mocked SMTP gateway
        assert client.post(f"/api/jobs/{job_id}/send", json={}).status_code == 200
        done = _wait_job(client, job_id, {"completed", "failed"})
        assert done["status"] == "completed"
        assert sent_log[-1]["path"].endswith(".pdf")

        # 7. Error-handling HTTP contract regression
        assert client.get("/api/jobs/nonexistent").status_code == 404
        assert client.post("/api/jobs/nonexistent/repack", json={}).status_code == 404
        assert client.post("/api/jobs/nonexistent/send", json={}).status_code == 404
        assert client.post("/api/jobs/from-paths", json={"paths": [str(tmp_path / "missing.zip")]}).status_code == 400
        assert client.post("/api/open-external-url", json={"url": "file:///etc/passwd"}).status_code == 400

        # 8. Delete job removes both job dir and output dir
        assert client.delete(f"/api/jobs/{job_id}").status_code == 200
        assert client.get(f"/api/jobs/{job_id}").status_code == 404
        assert not container.job_repo.job_dir(job_id).exists()
    finally:
        container.job_service.shutdown()


def test_crash_recovery_and_aws_ses_size_guard_regression(tmp_path: Path):
    # Write two persisted job.json files simulating crash mid-build and mid-send
    jobs_dir = tmp_path / "jobs"
    (jobs_dir / "crashed_opt").mkdir(parents=True)
    (jobs_dir / "crashed_send").mkdir(parents=True)

    opt_state = JobState(
        job_id="crashed_opt",
        book_title="崩溃任务1",
        status="optimizing",
        progress=45,
        created_at="2026-12-19 10:00:00",
        updated_at="2026-12-19 10:00:00",
    )
    (jobs_dir / "crashed_opt" / "job.json").write_text(opt_state.model_dump_json(), encoding="utf-8")

    send_state = JobState(
        job_id="crashed_send",
        book_title="崩溃任务2",
        status="sending",
        progress=100,
        created_at="2026-12-19 10:01:00",
        updated_at="2026-12-19 10:01:00",
        volumes=[
            VolumeArtifact(
                volume_index=1,
                total_volumes=1,
                title="崩溃任务2",
                filename="崩溃任务2.epub",
                file_path=str(tmp_path / "dummy.epub"),
                size_bytes=1024,
                page_count=1,
                send_status="sending",
            )
        ],
    )
    (jobs_dir / "crashed_send" / "job.json").write_text(send_state.model_dump_json(), encoding="utf-8")

    container = AppContainer.build(
        config_path=tmp_path / "config.json",
        jobs_dir=jobs_dir,
        output_dir=tmp_path / "output",
    )
    try:
        j1 = container.job_service.get_job("crashed_opt")
        j2 = container.job_service.get_job("crashed_send")
        assert j1 is not None and j1.status == "failed"
        assert j2 is not None and j2.status == "ready"
        assert j2.volumes[0].send_status == "pending"
    finally:
        container.job_service.shutdown()

    # AWS SES 28.5 MB raw attachment size guard
    oversized = tmp_path / "huge.epub"
    with oversized.open("wb") as f:
        f.seek(29 * 1024 * 1024)
        f.write(b"\x00")
    cfg = SmtpConfigPublic(
        provider="qq",
        smtp_host="smtp.qq.com",
        smtp_port=465,
        use_ssl=True,
        sender_email="u@qq.com",
        kindle_email="u@kindle.com",
    )
    with pytest.raises(MailDeliveryError, match="40 MB"):
        send_epub_file(cfg, "1234567890abcdef", oversized)


def test_backward_compatibility_with_real_portable_data_schema():
    """Verify real existing portable dist/data JSON files parse cleanly under DDD models."""
    dist_jobs = Path(__file__).resolve().parent.parent / "dist" / "data" / "jobs"
    if not dist_jobs.exists():
        pytest.skip("No portable dist/data/jobs directory present")
    for jf in dist_jobs.glob("*/job.json"):
        state = JobState.model_validate_json(jf.read_text(encoding="utf-8"))
        assert state.job_id
        assert state.book_title


def test_pdf_ready_stage_message_and_delete_during_send_race(tmp_path: Path):
    """Regression: PDF stage message label + deleting a job mid-send aborts background loop cleanly."""
    from kindle_helper.domain.entities.manga_job import MangaJob
    from kindle_helper.domain.value_objects import CleanReport, PageItem

    pdf_job = MangaJob.create("PDF直出测试", ["a.zip"], ProcessOptions(output_format="pdf"))
    pdf_job.mark_ready(
        pages=[
            PageItem(
                index=1,
                page_id="p00001",
                source_name="1.png",
                filename="p00001.jpg",
                width=1072,
                height=1448,
                size_bytes=50_000,
                included=True,
            )
        ],
        volumes=[
            VolumeArtifact(
                volume_index=1,
                total_volumes=1,
                title="PDF直出测试",
                filename="PDF直出测试.pdf",
                file_path=str(tmp_path / "a.pdf"),
                size_bytes=60_000,
                page_count=1,
            )
        ],
        report=CleanReport(final_page_count=1),
    )
    assert "PDF" in pdf_job.to_state().stage_message
    assert "EPUB" not in pdf_job.to_state().stage_message

    # Delete-mid-send race check: deleting job while volume 1 is sending stops cleanly before volume 2
    sent_vols: list[str] = []
    container_ref: list[AppContainer] = []
    job_id_ref: list[str] = []

    def deleting_sender(config, auth_code, epub_path, subject=None, status_cb=None, **kwargs):
        sent_vols.append(Path(epub_path).name)
        container_ref[0].job_service.delete_job(job_id_ref[0])

    container = AppContainer.build(
        config_path=tmp_path / "cfg.json",
        jobs_dir=tmp_path / "jobs",
        output_dir=tmp_path / "out",
        sender_fn=deleting_sender,
    )
    container_ref.append(container)
    try:
        from kindle_helper.domain.value_objects import SmtpConfigUpdate

        container.config_repo.update_smtp(
            SmtpConfigUpdate(
                provider="qq",
                smtp_host="smtp.qq.com",
                smtp_port=465,
                use_ssl=True,
                sender_email="u@qq.com",
                kindle_email="u@kindle.com",
                auth_code="1234567890abcdef",
                send_interval_sec=1.0,
            )
        )
        v1 = tmp_path / "v1.epub"
        v2 = tmp_path / "v2.epub"
        v1.write_bytes(b"PK\x03\x04v1")
        v2.write_bytes(b"PK\x03\x04v2")

        job = MangaJob.create("删除竞态测试", ["a.zip"], ProcessOptions())
        job.mark_ready(
            pages=[],
            volumes=[
                VolumeArtifact(
                    volume_index=1,
                    total_volumes=2,
                    title="V1",
                    filename="v1.epub",
                    file_path=str(v1),
                    size_bytes=10,
                    page_count=1,
                ),
                VolumeArtifact(
                    volume_index=2,
                    total_volumes=2,
                    title="V2",
                    filename="v2.epub",
                    file_path=str(v2),
                    size_bytes=10,
                    page_count=1,
                ),
            ],
            report=CleanReport(),
        )
        job_id_ref.append(job.job_id)
        container.job_service._jobs[job.job_id] = job
        container.job_repo.save(job)
        container.job_service._execute_send_volumes(job.job_id)

        assert sent_vols == ["v1.epub"]
        assert container.job_service.get_job(job.job_id) is None
    finally:
        container.job_service.shutdown()


def test_frontend_dom_ids_and_requirements_regression():
    """Verify every DOM id referenced in web/app.js exists in web/index.html and numpy is in requirements.txt."""
    import re

    root = Path(__file__).resolve().parent.parent
    html = (root / "web" / "index.html").read_text(encoding="utf-8")
    js = (root / "web" / "app.js").read_text(encoding="utf-8")
    reqs = (root / "requirements.txt").read_text(encoding="utf-8").lower()

    html_ids = set(re.findall(r'\bid="([^"]+)"', html))
    js_ids = set(re.findall(r'\$\("([^"]+)"\)', js))
    assert not (js_ids - html_ids), f"Missing HTML IDs referenced by web/app.js: {sorted(js_ids - html_ids)}"
    for pkg in ("fastapi", "uvicorn", "pydantic", "pillow", "numpy", "pymupdf", "py7zr", "pywebview"):
        assert pkg in reqs, f"Missing runtime dependency in requirements.txt: {pkg}"

