from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pymupdf
import py7zr
from PIL import Image, ImageDraw

from kindle_helper.ingest import detect_file_type, ingest_inputs


def _make_png_bytes(w: int = 300, h: int = 420, color: tuple[int, int, int] = (200, 200, 200)) -> bytes:
    im = Image.new("RGB", (w, h), color=color)
    draw = ImageDraw.Draw(im)
    draw.rectangle([20, 20, w - 20, h - 20], outline=(10, 10, 10), width=4)
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()


def test_fake_extension_nested_zip_junk_and_gbk(tmp_path: Path):
    # Inner zip with authentic legacy GBK-encoded Chinese filename (UTF-8 flag bit = 0)
    inner_zip = tmp_path / "inner.zip"
    gbk_name_bytes = "第2话/页1.png".encode("gb18030")
    placeholder = ("A" * len(gbk_name_bytes)).encode("ascii")
    with zipfile.ZipFile(inner_zip, "w") as zf:
        zf.writestr(placeholder.decode("ascii"), _make_png_bytes(color=(180, 220, 180)))
    # Patch placeholder bytes with raw GBK bytes (flag_bits 0x800 remains 0, just like legacy WinRAR)
    inner_bytes = inner_zip.read_bytes().replace(placeholder, gbk_name_bytes)
    inner_zip.write_bytes(inner_bytes)

    # Outer zip disguised with .rar extension + junk + corrupt png + nested zip
    disguised = tmp_path / "manga_vol1.rar"
    with zipfile.ZipFile(disguised, "w") as zf:
        zf.writestr("第1话/10.png", _make_png_bytes(color=(220, 180, 180)))
        zf.writestr("第1话/2.png", _make_png_bytes(color=(180, 180, 220)))
        zf.writestr("第1话/cover.png", _make_png_bytes(color=(240, 240, 200)))
        zf.writestr("__MACOSX/._cover.png", b"mac junk")
        zf.writestr("Thumbs.db", b"win junk")
        zf.writestr("汉化组招募.txt", "广告内容".encode("utf-8"))
        zf.writestr("第1话/broken.png", b"\x89PNG\r\n\x1a\nCORRUPT_DATA")
        zf.writestr("第2话_嵌套.zip", inner_zip.read_bytes())

    assert detect_file_type(disguised) == "zip"

    extracted, report = ingest_inputs([disguised], tmp_path / "work")
    assert len(extracted) == 4
    assert any("伪装后缀" in w for w in report.warnings)
    assert any("broken.png" in c for c in report.corrupted_files)
    assert any("汉化组招募.txt" in j for j in report.skipped_junk_files)

    # Check cover first, then 2.png before 10.png, and decoded Chinese in nested zip
    logical_paths = [e.logical_path for e in extracted]
    assert logical_paths[0].endswith("cover.png")
    assert logical_paths[1].endswith("2.png")
    assert logical_paths[2].endswith("10.png")
    assert "第2话/页1.png" in logical_paths[3]


def test_7z_and_pdf_extraction(tmp_path: Path):
    # Create a 7z archive with a WebP image
    img_src = tmp_path / "p01.webp"
    Image.new("RGB", (400, 600), (120, 150, 200)).save(img_src, format="WEBP")
    archive_7z = tmp_path / "01_ch.7z"
    with py7zr.SevenZipFile(archive_7z, "w") as sz:
        sz.write(img_src, arcname="01.webp")

    # Create a 2-page PDF: page 1 pure scanned full-page image, page 2 vector/text composite
    pdf_path = tmp_path / "02_ch.pdf"
    doc = pymupdf.open()
    # Page 1: full-bleed scanned raster image
    p1 = doc.new_page(width=400, height=560)
    p1.insert_image(p1.rect, stream=_make_png_bytes(400, 560))
    # Page 2: vector drawing + text
    p2 = doc.new_page(width=400, height=560)
    p2.draw_rect(pymupdf.Rect(30, 30, 370, 530), color=(0, 0, 0), width=2)
    p2.insert_text((80, 200), "Manga Dialogue Test Page", fontsize=22)
    doc.save(pdf_path)
    doc.close()

    extracted, report = ingest_inputs([archive_7z, pdf_path], tmp_path / "work", pdf_dpi=180)
    assert len(extracted) == 3
    assert report.detected_formats.get("7Z") == 1
    assert report.detected_formats.get("PDF") == 1
    assert extracted[1].origin_note == "PDF 原图直抽"
    assert extracted[2].origin_note == "PDF 高清渲染"
