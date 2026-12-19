from __future__ import annotations

import io
import json
import time
import zipfile
from pathlib import Path

import pymupdf
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from kindle_helper.config import ConfigStore
from kindle_helper.mailer import MailerError, build_epub_mime_message, _validate_smtp_inputs
from kindle_helper.models import SmtpConfigPublic, SmtpConfigUpdate
from kindle_helper.pipeline import JobManager
from kindle_helper.server import create_app


def _make_sample_png(color: tuple[int, int, int]) -> bytes:
    im = Image.new("RGB", (600, 840), color)
    draw = ImageDraw.Draw(im)
    draw.rectangle([60, 60, 540, 780], outline=(10, 10, 10), width=6)
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()


def test_dpapi_config_encrypts_auth_code(tmp_path: Path):
    cfg_path = tmp_path / "config.json"
    store = ConfigStore(config_path=cfg_path)
    secret = "abcdefghijklmnop"
    pub = store.update_smtp(
        SmtpConfigUpdate(
            provider="qq",
            smtp_host="smtp.qq.com",
            smtp_port=465,
            use_ssl=True,
            sender_email="123456@qq.com",
            kindle_email="reader@kindle.com",
            auth_code=secret,
        )
    )
    assert pub.has_auth_code is True
    assert secret not in pub.auth_code_hint

    raw_disk = cfg_path.read_text(encoding="utf-8")
    assert secret not in raw_disk
    assert "dpapi:" in raw_disk or "b64:" in raw_disk

    _, decrypted = store.get_smtp_secret()
    assert decrypted == secret


def test_mime_chinese_filename_and_cn_kindle_rejection(tmp_path: Path):
    epub = tmp_path / "灌篮高手_第1卷_共3卷.epub"
    epub.write_bytes(b"PK\x03\x04dummy-epub-bytes")
    msg = build_epub_mime_message("123456@QQ.COM", "READER@KINDLE.COM", epub, "KindleHelper: Convert 灌篮高手")
    raw_wire = msg.as_bytes()
    # Must be pure 7-bit ASCII wire payload with plain ASCII filename="..." (NO RFC 2231 filename*=)
    raw_wire.decode("ascii")
    assert b"filename*=" not in raw_wire
    assert b'filename="' in raw_wire and b"_vol1_of_3.epub" in raw_wire
    assert b"From: 123456@qq.com" in raw_wire
    assert b"To: reader@kindle.com" in raw_wire
    assert b"Date: " in raw_wire
    assert b"Message-ID: " in raw_wire
    assert "convert" not in msg["Subject"].lower()

    msg_cn_only = build_epub_mime_message("123456@qq.com", "reader@kindle.com", epub, "KindleHelper: 灌篮高手")
    assert msg_cn_only["Subject"] == "KindleHelper Book Delivery"

    # @kindle.cn is now allowed (active amazon.com accounts with China region use @kindle.cn via US-East MX)
    cn_cfg = SmtpConfigPublic(
        provider="qq",
        smtp_host="smtp.qq.com",
        smtp_port=465,
        use_ssl=True,
        sender_email="123456@qq.com",
        kindle_email="user@kindle.cn",
    )
    _validate_smtp_inputs(cn_cfg, "1234567890abcdef", require_kindle=True)

    bad_cfg = SmtpConfigPublic(
        provider="qq",
        smtp_host="smtp.qq.com",
        smtp_port=465,
        use_ssl=True,
        sender_email="123456@qq.com",
        kindle_email="not-an-email",
    )
    try:
        _validate_smtp_inputs(bad_cfg, "1234567890abcdef", require_kindle=True)
        assert False, "Expected MailerError for invalid Kindle email"
    except MailerError as exc:
        assert "Kindle 收件邮箱" in str(exc)


def test_end_to_end_upload_clean_repack_and_mock_send(tmp_path: Path):
    sent_calls: list[dict] = []

    def fake_sender(config, auth_code, epub_path, subject=None, status_cb=None, **kwargs):
        assert config.sender_email == "123456@qq.com"
        assert config.kindle_email == "mykpw3@kindle.com"
        assert auth_code == "qqauthcode123456"
        assert Path(epub_path).is_file()
        sent_calls.append({"file": Path(epub_path).name, "subject": subject})

    store = ConfigStore(config_path=tmp_path / "config.json")
    manager = JobManager(
        config_store=store,
        jobs_dir=tmp_path / "jobs",
        output_dir=tmp_path / "output",
        sender_fn=fake_sender,
    )
    app = create_app(config_store=store, job_manager=manager)
    client = TestClient(app)

    # 1. Home UI, Meta & Preflight check
    assert client.get("/").status_code == 200
    meta = client.get("/api/meta").json()
    assert any(d["id"] == "kpw3" for d in meta["device_profiles"])
    pf = client.get("/api/preflight?check_network=false")
    assert pf.status_code == 200
    pf_data = pf.json()
    item_ids = {it["id"] for it in pf_data["items"]}
    assert {"runtime", "core_libs", "webview2", "rar_extractor", "storage", "smtp_net"}.issubset(item_ids)
    assert any(it["id"] == "core_libs" and it["status"] == "ok" for it in pf_data["items"])

    # 2. Save QQ Mail SMTP config
    res = client.put(
        "/api/config/smtp",
        json={
            "provider": "qq",
            "smtp_host": "smtp.qq.com",
            "smtp_port": 465,
            "use_ssl": True,
            "sender_email": "123456@qq.com",
            "kindle_email": "mykpw3@kindle.com",
            "auth_code": "qqauthcode123456",
            "send_interval_sec": 1.0,
        },
    )
    assert res.status_code == 200
    assert res.json()["has_auth_code"] is True

    # 3. Upload a messy ZIP + a 1-page PDF merged into 1 manga book
    zip_buf = io.BytesIO()
    with zipfile.ZipFile(zip_buf, "w") as zf:
        zf.writestr("01.png", _make_sample_png((200, 200, 200)))
        zf.writestr("02.png", _make_sample_png((170, 170, 170)))
        zf.writestr("ad_info.txt", b"junk")
    zip_bytes = zip_buf.getvalue()

    pdf_doc = pymupdf.open()
    page = pdf_doc.new_page(width=400, height=560)
    page.insert_image(page.rect, stream=_make_sample_png((140, 140, 140)))
    pdf_bytes = pdf_doc.tobytes()
    pdf_doc.close()

    up = client.post(
        "/api/jobs/upload",
        data={
            "book_title": "海贼王测试卷",
            "batch_mode": "merge",
            "options_json": json.dumps({"device_profile": "kpw3", "reading_direction": "rtl", "max_volume_mb": 25}),
        },
        files=[
            ("files", ("part1.zip", zip_bytes, "application/zip")),
            ("files", ("part2.pdf", pdf_bytes, "application/pdf")),
        ],
    )
    assert up.status_code == 200
    job_id = up.json()["jobs"][0]["job_id"]

    # Wait for background processing to finish
    job = None
    for _ in range(100):
        job = client.get(f"/api/jobs/{job_id}").json()
        if job["status"] in ("ready", "completed", "failed"):
            break
        time.sleep(0.05)

    assert job is not None and job["status"] == "ready", f"Unexpected job state: {job}"
    assert len(job["pages"]) == 3
    assert len(job["volumes"]) == 1
    assert any("ad_info.txt" in x for x in job["report"]["skipped_junk_files"])

    # Verify page preview image endpoint
    img_res = client.get(f"/api/jobs/{job_id}/pages/{job['pages'][0]['filename']}")
    assert img_res.status_code == 200
    assert img_res.headers["content-type"] == "image/jpeg"

    # 4. Repack excluding page 2 (simulate removing an ad page), promoting page 3 as cover, and renaming title
    keep_ids = [job["pages"][0]["page_id"], job["pages"][2]["page_id"]]
    rep = client.post(
        f"/api/jobs/{job_id}/repack",
        json={
            "included_page_ids": keep_ids,
            "book_title": "海贼王精简版",
            "cover_page_id": job["pages"][2]["page_id"],
        },
    )
    assert rep.status_code == 200
    rep_job = rep.json()
    assert rep_job["volumes"][0]["page_count"] == 2
    assert rep_job["book_title"] == "海贼王精简版"
    assert rep_job["pages"][0]["page_id"] == job["pages"][2]["page_id"]

    # 4b. Upload custom RGB cover image -> becomes Page 1 and repacks EPUB with RGB cover
    cov_res = client.post(
        f"/api/jobs/{job_id}/cover",
        files=[("file", ("my_cover.png", _make_sample_png((210, 80, 60)), "image/png"))],
    )
    assert cov_res.status_code == 200
    cov_job = cov_res.json()
    assert cov_job["pages"][0]["page_id"].startswith("cover_")
    assert cov_job["volumes"][0]["page_count"] == 3

    # Download EPUB endpoint check + verify embedded cover.jpg is RGB & Amazon-sized (>=625px)
    dl = client.get(f"/api/jobs/{job_id}/volumes/1/download")
    assert dl.status_code == 200
    assert dl.content[:4] == b"PK\x03\x04"
    with zipfile.ZipFile(io.BytesIO(dl.content), "r") as zf:
        with Image.open(io.BytesIO(zf.read("OEBPS/Images/cover.jpg"))) as cov_im:
            assert cov_im.mode == "RGB"
            assert min(cov_im.size) >= 625 and max(cov_im.size) >= 1000

    # 5. Send via mocked QQ Mail SMTP
    send_res = client.post(f"/api/jobs/{job_id}/send", json={})
    assert send_res.status_code == 200
    for _ in range(100):
        job = client.get(f"/api/jobs/{job_id}").json()
        if job["status"] == "completed":
            break
        time.sleep(0.05)

    assert job["status"] == "completed"
    assert job["volumes"][0]["send_status"] == "sent"
    assert len(sent_calls) == 1
    assert "海贼王精简版" in sent_calls[0]["file"]
    manager.shutdown()
