from __future__ import annotations

import os
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

import pymupdf
from PIL import Image

from kindle_helper.epub_builder import build_connectivity_test_epub, build_epub_volumes
from kindle_helper.models import PageItem, ProcessOptions


def _create_noisy_jpeg(path: Path, w: int = 800, h: int = 1100) -> int:
    raw = os.urandom(w * h)
    im = Image.frombytes("L", (w, h), raw)
    im.save(path, format="JPEG", quality=85, progressive=False)
    return path.stat().st_size


def test_epub3_structure_and_balanced_splitting(tmp_path: Path):
    pages_dir = tmp_path / "pages"
    pages_dir.mkdir()
    pages: list[PageItem] = []

    for i in range(1, 9):
        fname = f"p{i:05d}.jpg"
        sz = _create_noisy_jpeg(pages_dir / fname, 700, 950)
        pages.append(
            PageItem(
                index=i,
                page_id=f"p{i:05d}",
                source_name=f"src_{i}.png",
                filename=fname,
                width=700,
                height=950,
                size_bytes=sz,
                included=True,
            )
        )

    opts = ProcessOptions(
        device_profile="kpw3",
        output_format="epub",
        reading_direction="rtl",
        split_mode="split",
        max_volume_mb=0.75,
    )
    volumes = build_epub_volumes(
        book_title="测试漫画",
        author="KindleHelper",
        pages=pages,
        pages_dir=pages_dir,
        out_dir=tmp_path / "out",
        options=opts,
    )

    assert len(volumes) >= 2
    assert sum(v.page_count for v in volumes) == 8

    for vol in volumes:
        epub_path = Path(vol.file_path)
        assert epub_path.is_file()
        assert vol.size_bytes <= int(0.75 * 1024 * 1024)

        with zipfile.ZipFile(epub_path, "r") as zf:
            infos = zf.infolist()
            assert infos[0].filename == "mimetype"
            assert infos[0].compress_type == zipfile.ZIP_STORED
            assert zf.read("mimetype") == b"application/epub+zip"

            names = set(zf.namelist())
            assert "META-INF/container.xml" in names
            assert "OEBPS/content.opf" in names
            assert "OEBPS/nav.xhtml" in names
            assert "OEBPS/toc.ncx" in names
            assert "OEBPS/Images/cover.jpg" in names
            assert "OEBPS/Text/cover.xhtml" in names
            assert "OEBPS/Text/colophon.xhtml" in names

            # Verify every XML/XHTML parses cleanly
            for n in names:
                if n.endswith((".xml", ".opf", ".ncx", ".xhtml")):
                    ET.fromstring(zf.read(n))

            opf = zf.read("OEBPS/content.opf").decode("utf-8")
            nav = zf.read("OEBPS/nav.xhtml").decode("utf-8")
            cover_xhtml = zf.read("OEBPS/Text/cover.xhtml").decode("utf-8")
            css = zf.read("OEBPS/style.css").decode("utf-8")
            # Ensure zero EPUB 3.0 / CSS / Amazon Send-to-Kindle rule violations
            assert "pre-paginated" not in opf
            assert "fixed-layout" not in opf
            assert "page-progression-direction" not in opf
            assert "XHTML 1.1" not in cover_xhtml
            assert "<svg" not in cover_xhtml
            assert "background-color" not in css
            assert "max-height: 100%" not in css
            assert "@page {\n  margin: 0;\n}" in css
            assert 'version="3.0"' in opf
            assert 'property="dcterms:modified"' in opf
            assert 'properties="cover-image"' in opf
            assert '<meta name="cover" content="cover-img"/>' in opf
            expected_start = "Text/p00002.xhtml" if vol.page_count > 1 else "Text/colophon.xhtml"
            assert 'epub:type="cover" href="Text/cover.xhtml"' in nav
            assert f'epub:type="bodymatter" href="{expected_start}"' in nav


def test_kpw3_pdf_output_and_splitting(tmp_path: Path):
    pages_dir = tmp_path / "pages"
    pages_dir.mkdir()
    pages: list[PageItem] = []

    for i in range(1, 5):
        fname = f"p{i:05d}.jpg"
        sz = _create_noisy_jpeg(pages_dir / fname, 1072, 1448)
        pages.append(
            PageItem(
                index=i,
                page_id=f"p{i:05d}",
                source_name=f"src_{i}.png",
                filename=fname,
                width=1072,
                height=1448,
                size_bytes=sz,
                included=True,
            )
        )

    opts = ProcessOptions(device_profile="kpw3", output_format="pdf", max_volume_mb=25.0)
    volumes = build_epub_volumes(
        book_title="KPW3瘦身PDF测试",
        author="KindleHelper",
        pages=pages,
        pages_dir=pages_dir,
        out_dir=tmp_path / "pdf_out",
        options=opts,
    )
    assert len(volumes) == 1
    pdf_path = Path(volumes[0].file_path)
    assert pdf_path.suffix == ".pdf"
    doc = pymupdf.open(pdf_path)
    assert len(doc) == 4
    # Exact KPW3 300-DPI 6-inch physical page size (~257.28 x 347.52 pt)
    assert abs(doc[0].rect.width - (1072 / 300 * 72)) < 1.0
    assert abs(doc[0].rect.height - (1448 / 300 * 72)) < 1.0
    doc.close()


def test_connectivity_test_epub_valid(tmp_path: Path):
    out = build_connectivity_test_epub(tmp_path / "test_conn.epub")
    assert out.is_file()
    assert out.stat().st_size > 10_000
    with zipfile.ZipFile(out, "r") as zf:
        assert zf.infolist()[0].filename == "mimetype"
        assert "OEBPS/nav.xhtml" in zf.namelist()
        assert "OEBPS/Images/cover.jpg" in zf.namelist()
        assert "OEBPS/Text/cover.xhtml" in zf.namelist()
        assert "OEBPS/Text/colophon.xhtml" in zf.namelist()
        opf = zf.read("OEBPS/content.opf").decode("utf-8")
        nav = zf.read("OEBPS/nav.xhtml").decode("utf-8")
        assert 'version="3.0"' in opf
        assert "pre-paginated" not in opf
        assert "fixed-layout" not in opf
        assert 'properties="cover-image"' in opf
        assert '<meta name="cover" content="cover-img"/>' in opf
        assert 'epub:type="cover" href="Text/cover.xhtml"' in nav
        assert 'epub:type="bodymatter" href="Text/colophon.xhtml"' in nav


def test_amazon_stk_strict_ocf_xml_manifest_and_jpeg_compliance(tmp_path: Path):
    """Comprehensive EPUB 2.0 / OCF / Amazon Send-to-Kindle rule compliance audit."""
    import io

    pages_dir = tmp_path / "pages"
    pages_dir.mkdir()
    pages: list[PageItem] = []
    for i in range(1, 5):
        fname = f"p{i:05d}.jpg"
        sz = _create_noisy_jpeg(pages_dir / fname, 600, 800)
        pages.append(
            PageItem(
                index=i,
                page_id=f"p{i:05d}",
                source_name=f"src_{i}.jpg",
                filename=fname,
                width=600,
                height=800,
                size_bytes=sz,
                included=True,
            )
        )

    # Deliberately test illegal XML 1.0 control chars + XML special chars in title/author
    weird_title = "测试漫画\x0b <合集&特别篇>\x00"
    volumes = build_epub_volumes(
        book_title=weird_title,
        author="   ",
        pages=pages,
        pages_dir=pages_dir,
        out_dir=tmp_path / "out",
        options=ProcessOptions(split_mode="single_keep"),
    )
    assert len(volumes) == 1
    epub_path = Path(volumes[0].file_path)

    # 1. Raw OCF byte-level check: mimetype MUST start at offset 30, payload at 38, no extra field
    raw_zip = epub_path.read_bytes()
    assert raw_zip[30:38] == b"mimetype"
    assert raw_zip[38:58] == b"application/epub+zip"

    with zipfile.ZipFile(epub_path, "r") as zf:
        first_info = zf.infolist()[0]
        assert first_info.filename == "mimetype"
        assert first_info.compress_type == zipfile.ZIP_STORED
        assert first_info.extra == b""
        assert first_info.flag_bits == 0

        # 2. Parse container.xml -> OPF -> NCX and verify 1-to-1 manifest/ZIP/spine/NCX integrity
        ns_opf = {"opf": "http://www.idpf.org/2007/opf", "dc": "http://purl.org/dc/elements/1.1/"}
        ns_ncx = {"ncx": "http://www.daisy.org/z3986/2005/ncx/"}
        opf_root = ET.fromstring(zf.read("OEBPS/content.opf"))
        ncx_root = ET.fromstring(zf.read("OEBPS/toc.ncx"))

        opf_uid = opf_root.findtext("opf:metadata/dc:identifier", namespaces=ns_opf)
        ncx_uid = ncx_root.find("ncx:head/ncx:meta[@name='dtb:uid']", namespaces=ns_ncx).attrib["content"]
        assert opf_uid and opf_uid == ncx_uid

        dc_title = opf_root.findtext("opf:metadata/dc:title", namespaces=ns_opf)
        dc_creator = opf_root.findtext("opf:metadata/dc:creator", namespaces=ns_opf)
        assert dc_title == "测试漫画 <合集&特别篇>"
        assert dc_creator == "KindleHelper"

        manifest_items = {
            el.attrib["id"]: el.attrib["href"]
            for el in opf_root.findall("opf:manifest/opf:item", namespaces=ns_opf)
        }
        expected_oebps_files = {f"OEBPS/{href}" for href in manifest_items.values()}
        actual_oebps_files = {n for n in zf.namelist() if n.startswith("OEBPS/") and n != "OEBPS/content.opf"}
        assert expected_oebps_files == actual_oebps_files

        for itemref in opf_root.findall("opf:spine/opf:itemref", namespaces=ns_opf):
            assert itemref.attrib["idref"] in manifest_items

        ncx_srcs = [
            el.attrib["src"] for el in ncx_root.findall(".//ncx:content", namespaces=ns_ncx)
        ]
        assert "Text/cover.xhtml" in ncx_srcs
        assert "Text/p00002.xhtml" in ncx_srcs
        for src in ncx_srcs:
            assert src in manifest_items.values()

        # 3. Verify cover.jpg is strictly 3-channel baseline RGB JPEG (never CMYK, never progressive)
        cover_bytes = zf.read("OEBPS/Images/cover.jpg")
        assert b"\xff\xc2" not in cover_bytes  # SOF2 progressive JPEG marker forbidden
        with Image.open(io.BytesIO(cover_bytes)) as cov:
            assert cov.mode == "RGB"
            assert cov.format == "JPEG"

