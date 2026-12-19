from __future__ import annotations

from pathlib import Path

import pytest

from kindle_helper.domain.entities.manga_job import MangaJob
from kindle_helper.domain.exceptions import DomainValidationError, InvalidJobStateError
from kindle_helper.domain.services.book_naming import (
    infer_book_title,
    make_ascii_attachment_name,
    sanitize_filename,
    sanitize_mail_subject,
    xml_text,
)
from kindle_helper.domain.services.volume_partitioner import partition_pages_balanced
from kindle_helper.domain.value_objects import CleanReport, PageItem, ProcessOptions, VolumeArtifact


def _sample_pages(count: int = 4, size: int = 100_000) -> list[PageItem]:
    return [
        PageItem(
            index=i,
            page_id=f"p{i:05d}",
            source_name=f"{i}.jpg",
            filename=f"p{i:05d}.jpg",
            width=800,
            height=1200,
            size_bytes=size,
            included=True,
        )
        for i in range(1, count + 1)
    ]


def _sample_volumes(count: int = 2) -> list[VolumeArtifact]:
    return [
        VolumeArtifact(
            volume_index=i,
            total_volumes=count,
            title=f"测试书 ({i}/{count})",
            filename=f"测试书_第{i}卷_共{count}卷.epub",
            file_path=f"/tmp/v{i}.epub",
            size_bytes=500_000,
            page_count=2,
            send_status="pending",
        )
        for i in range(1, count + 1)
    ]


def test_manga_job_lifecycle_and_invariants():
    job = MangaJob.create(book_title="  ", input_filenames=["a.zip"], options=ProcessOptions(), author="")
    assert job.book_title == "未命名漫画"
    assert job.author == "KindleHelper"
    assert job.status == "queued"

    # Cannot repack or send while queued/busy
    with pytest.raises(InvalidJobStateError):
        job.prepare_repack()
    with pytest.raises(InvalidJobStateError):
        job.begin_send()

    job.mark_ingesting(10, "解包中")
    assert job.status == "ingesting"
    job.mark_optimizing(50, "优化中")
    assert job.status == "optimizing"

    pages = _sample_pages(4)
    vols = _sample_volumes(2)
    job.mark_packaging(pages, CleanReport(final_page_count=4), "打包中")
    assert job.status == "packaging"

    job.mark_ready(pages, vols, CleanReport(final_page_count=4))
    assert job.status == "ready"
    assert job.to_state().progress == 100

    # Cannot exclude all pages
    with pytest.raises(DomainValidationError):
        job.prepare_repack(included_page_ids=[])


def test_manga_job_cover_promotion_and_custom_cover_replace():
    job = MangaJob.create(book_title="测试漫画卷", input_filenames=["a.zip"], options=ProcessOptions())
    job.mark_ready(_sample_pages(4), _sample_volumes(1), CleanReport(final_page_count=4))

    # Promote page 3 (even if previously excluded) -> moves to index 1 and becomes included
    title, opts, new_pages = job.prepare_repack(
        included_page_ids=["p00001", "p00002"],
        cover_page_id="p00003",
        book_title="新书名",
        output_format="pdf",
        split_mode="single_keep",
    )
    assert title == "新书名"
    assert opts.output_format == "pdf"
    assert opts.split_mode == "single_keep"
    assert new_pages[0].page_id == "p00003"
    assert new_pages[0].included is True
    assert [p.index for p in new_pages] == [1, 2, 3, 4]
    job.commit_repack(title, opts, new_pages, _sample_volumes(1), fit_note="note1")
    assert "note1" in job.report.warnings

    # First custom cover prepends and preserves existing page 1
    cov1 = PageItem(
        index=1,
        page_id="cover_111111",
        source_name="c1.jpg",
        filename="cover_111111.jpg",
        width=864,
        height=1152,
        size_bytes=90_000,
        included=True,
    )
    replaced1 = job.apply_custom_cover(cov1)
    assert replaced1 is None
    assert len(job.pages) == 5
    assert job.pages[0].page_id == "cover_111111"

    # Second custom cover replaces the previous custom cover and returns its filename for cleanup
    cov2 = PageItem(
        index=1,
        page_id="cover_222222",
        source_name="c2.jpg",
        filename="cover_222222.jpg",
        width=864,
        height=1152,
        size_bytes=95_000,
        included=True,
    )
    replaced2 = job.apply_custom_cover(cov2)
    assert replaced2 == "cover_111111.jpg"
    assert len(job.pages) == 5
    assert job.pages[0].page_id == "cover_222222"


def test_manga_job_crash_recovery_and_send_state_machine():
    # Interrupted during optimizing -> recovers to failed
    job_build = MangaJob.create("中断任务", ["a.zip"], ProcessOptions())
    job_build.mark_optimizing(40, "优化中")
    assert job_build.recover_from_restart() is True
    assert job_build.status == "failed"
    assert "中断" in job_build.to_state().error

    # Interrupted during sending -> recovers to ready and resets sending volume to pending
    job_send = MangaJob.create("发送任务", ["a.zip"], ProcessOptions())
    job_send.mark_ready(_sample_pages(4), _sample_volumes(2), CleanReport(final_page_count=4))
    job_send.begin_send()
    job_send.mark_volume_sent(1)
    job_send.mark_volume_sending(2, "测试书 (2/2)")
    assert job_send.recover_from_restart() is True
    assert job_send.status == "ready"
    assert job_send.volumes[0].send_status == "sent"
    assert job_send.volumes[1].send_status == "pending"

    # Default selection only picks pending/failed volume 2
    selected = job_send.select_volumes_to_send(None)
    assert [v.volume_index for v in selected] == [2]

    # Finish volume 2 -> completed; then default selection resends all
    job_send.begin_send()
    job_send.mark_volume_sent(2)
    job_send.finalize_send("reader@kindle.com", any_failed=False, first_error="")
    assert job_send.status == "completed"
    assert [v.volume_index for v in job_send.select_volumes_to_send(None)] == [1, 2]

    # Partial failure -> returns to ready with error
    job_send.begin_send()
    job_send.mark_volume_failed(2, "网络超时")
    job_send.finalize_send("reader@kindle.com", any_failed=True, first_error="网络超时")
    assert job_send.status == "ready"
    assert job_send.to_state().error == "网络超时"


def test_book_naming_and_volume_partitioner_domain_services(tmp_path: Path):
    assert xml_text("A\x00\x0b <B&C>\x1f") == "A &lt;B&amp;C&gt;"
    assert xml_text("   ", fallback="默认") == "默认"
    assert sanitize_filename('a:b*c?"d<e>|f') == "a_b_c__d_e__f"
    assert sanitize_filename("...", fallback="fb") == "fb"

    tar_gz = tmp_path / "进击的巨人.tar.gz"
    tar_gz.write_bytes(b"")
    assert infer_book_title([tar_gz]) == "进击的巨人"
    folder = tmp_path / "我的漫画目录"
    folder.mkdir()
    assert infer_book_title([folder]) == "我的漫画目录"
    assert infer_book_title([tar_gz, folder]) == "进击的巨人 等2项"
    assert infer_book_title([]) == "未命名漫画"

    # ASCII attachment naming rules
    cn_vol = make_ascii_attachment_name(Path("灌篮高手_第2卷_共3卷.epub"))
    assert cn_vol.startswith("KindleHelper_Manga_") and cn_vol.endswith("_vol2_of_3.epub")
    en_pdf = make_ascii_attachment_name(Path("OnePiece Vol 01.pdf"))
    assert en_pdf == "OnePiece_Vol_01.pdf"

    # Subject sanitization rules
    assert sanitize_mail_subject("KindleHelper: 测试漫画") == "KindleHelper Book Delivery"
    assert "convert" not in sanitize_mail_subject("Please CONVERT my PDF").lower()
    assert len(sanitize_mail_subject("A" * 120)) == 78

    # Volume partitioner rules
    assert partition_pages_balanced([], 20.0) == []
    pages = _sample_pages(10, size=300_000)
    assert len(partition_pages_balanced(pages, 0.0)) == 1
    buckets = partition_pages_balanced(pages, 1.0)
    assert len(buckets) >= 3
    assert sum(len(b) for b in buckets) == 10
