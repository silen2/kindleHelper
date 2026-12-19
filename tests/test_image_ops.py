from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

from kindle_helper.image_ops import autofit_pages_to_target_mb, process_images_for_kindle, slice_webtoon_strip, smart_auto_crop
from kindle_helper.ingest import ExtractedImage
from kindle_helper.models import PageItem, ProcessOptions


def test_transparent_png_flattens_to_white_and_resizes_for_kpw3(tmp_path: Path):
    # Create a colorful cover PNG + an oversized RGBA inner PNG with transparent outer area
    cover_src = tmp_path / "cover.png"
    cov = Image.new("RGBA", (1800, 2400), (0, 0, 0, 0))
    cdraw = ImageDraw.Draw(cov)
    cdraw.rectangle([200, 200, 1600, 2200], fill=(220, 60, 40, 255))
    cov.save(cover_src, format="PNG")

    src = tmp_path / "alpha_big.png"
    im = Image.new("RGBA", (2200, 3000), (0, 0, 0, 0))
    draw = ImageDraw.Draw(im)
    draw.rectangle([300, 300, 1900, 2700], fill=(40, 40, 40, 255))
    draw.rectangle([500, 500, 1700, 2500], fill=(255, 255, 255, 255))
    im.save(src, format="PNG")

    opts = ProcessOptions(
        device_profile="kpw3",
        grayscale=True,
        auto_crop=False,
        enhance_contrast=False,
        jpeg_quality=80,
    )
    pages, corrupted = process_images_for_kindle(
        [
            ExtractedImage(file_path=cover_src, logical_path="cover.png"),
            ExtractedImage(file_path=src, logical_path="alpha_big.png"),
        ],
        tmp_path / "pages",
        opts,
    )
    assert not corrupted
    assert len(pages) == 2

    # Page 1 (cover) stays full-color RGB with transparent corners flattened to white
    out_cov = Image.open(tmp_path / "pages" / pages[0].filename)
    assert out_cov.mode == "RGB"
    assert out_cov.width <= 1072 and out_cov.height <= 1448
    assert out_cov.getpixel((5, 5))[0] >= 245
    assert not out_cov.info.get("progressive")

    # Page 2+ (inner manga pages) convert to KPW3 16-level grayscale
    out_im = Image.open(tmp_path / "pages" / pages[1].filename)
    assert out_im.mode == "L"
    assert out_im.width <= 1072 and out_im.height <= 1448
    # Corner pixel MUST be white (transparent composited over white), NOT black!
    assert out_im.getpixel((5, 5)) >= 245
    assert not out_im.info.get("progressive")


def test_smart_auto_crop_trims_white_margins():
    im = Image.new("RGB", (1000, 1400), (255, 255, 255))
    draw = ImageDraw.Draw(im)
    draw.rectangle([180, 200, 820, 1200], fill=(50, 50, 50))
    cropped = smart_auto_crop(im)
    assert cropped.width < 700
    assert cropped.height < 1080


def test_rtl_and_ltr_double_page_spread_split(tmp_path: Path):
    # First image is a wide landscape cover — MUST NOT be split in half!
    cover_src = tmp_path / "00_cover.png"
    Image.new("RGB", (1800, 1200), (180, 90, 60)).save(cover_src)

    # Inner page: Left half is dark gray (40), Right half is light gray (200)
    src = tmp_path / "spread.png"
    im = Image.new("RGB", (2000, 1200), (40, 40, 40))
    draw = ImageDraw.Draw(im)
    draw.rectangle([1000, 0, 2000, 1200], fill=(200, 200, 200))
    im.save(src)

    # RTL: cover intact (1 page) + right half (light, ~200) first, left half (dark, ~40) second
    rtl_opts = ProcessOptions(
        reading_direction="rtl",
        spread_mode="split",
        auto_crop=False,
        enhance_contrast=False,
    )
    rtl_pages, _ = process_images_for_kindle(
        [
            ExtractedImage(file_path=cover_src, logical_path="00_cover.png"),
            ExtractedImage(file_path=src, logical_path="spread.png"),
        ],
        tmp_path / "rtl_pages",
        rtl_opts,
    )
    assert len(rtl_pages) == 3
    assert "封面" in rtl_pages[0].note
    assert "右" in rtl_pages[1].note and "左" in rtl_pages[2].note
    p1 = Image.open(tmp_path / "rtl_pages" / rtl_pages[1].filename)
    p2 = Image.open(tmp_path / "rtl_pages" / rtl_pages[2].filename)
    assert p1.getpixel((p1.width // 2, p1.height // 2)) > 170
    assert p2.getpixel((p2.width // 2, p2.height // 2)) < 80

    # LTR: cover intact + left half (dark) first, right half (light) second
    ltr_opts = ProcessOptions(
        reading_direction="ltr",
        spread_mode="split",
        auto_crop=False,
        enhance_contrast=False,
    )
    ltr_pages, _ = process_images_for_kindle(
        [
            ExtractedImage(file_path=cover_src, logical_path="00_cover.png"),
            ExtractedImage(file_path=src, logical_path="spread.png"),
        ],
        tmp_path / "ltr_pages",
        ltr_opts,
    )
    assert len(ltr_pages) == 3
    p1_l = Image.open(tmp_path / "ltr_pages" / ltr_pages[1].filename)
    p2_l = Image.open(tmp_path / "ltr_pages" / ltr_pages[2].filename)
    assert p1_l.getpixel((p1_l.width // 2, p1_l.height // 2)) < 80
    assert p2_l.getpixel((p2_l.width // 2, p2_l.height // 2)) > 170


def test_webtoon_vertical_strip_slices_on_gutters():
    # Create a 800 x 4200 vertical strip with 3 panels separated by clean white gutters
    im = Image.new("RGB", (800, 4200), (255, 255, 255))
    draw = ImageDraw.Draw(im)
    draw.rectangle([40, 40, 760, 1000], fill=(60, 60, 60))
    draw.rectangle([40, 1200, 760, 2300], fill=(80, 80, 80))
    draw.rectangle([40, 2500, 760, 3900], fill=(100, 100, 100))

    slices = slice_webtoon_strip(im, 1072, 1448)
    assert len(slices) >= 3
    for s in slices:
        assert s.width == 800
        assert s.height < 1600


def test_autofit_single_volume_shrinks_oversized_book(tmp_path: Path):
    import os

    pages_dir = tmp_path / "pages"
    pages_dir.mkdir()
    pages: list[PageItem] = []
    for i in range(1, 7):
        fname = f"p{i:05d}.jpg"
        out = pages_dir / fname
        if i == 1:
            # Realistic RGB cover (~80 KB) rather than pure random noise
            cov = Image.new("RGB", (900, 1200), (235, 225, 210))
            cdraw = ImageDraw.Draw(cov)
            cdraw.rectangle([80, 80, 820, 1120], outline=(40, 40, 40), width=12)
            cdraw.ellipse([250, 320, 650, 720], fill=(190, 70, 50))
            cov.save(out, format="JPEG", quality=88, progressive=False)
        else:
            im = Image.frombytes("L", (900, 1200), os.urandom(900 * 1200))
            im.save(out, format="JPEG", quality=92, progressive=False)
        pages.append(
            PageItem(
                index=i,
                page_id=f"p{i:05d}",
                source_name=fname,
                filename=fname,
                width=900,
                height=1200,
                size_bytes=out.stat().st_size,
                included=True,
            )
        )

    before_total = sum(p.size_bytes for p in pages)
    before_cover_bytes = pages[0].size_bytes
    note = autofit_pages_to_target_mb(pages, pages_dir, target_mb=1.2)
    after_total = sum(p.size_bytes for p in pages)
    assert note is not None
    assert after_total < before_total
    assert after_total <= int(1.25 * 1024 * 1024)
    # Cover page must remain untouched/uncompressed by inner-page autofit
    assert pages[0].size_bytes == before_cover_bytes
