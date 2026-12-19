from __future__ import annotations

import datetime as dt
import io
import uuid
import zipfile
from pathlib import Path

import pymupdf
from PIL import Image, ImageDraw, ImageFont

from ...domain.exceptions import DomainValidationError
from ...domain.services.book_naming import sanitize_filename, xml_text
from ...domain.services.volume_partitioner import partition_pages_balanced
from ...domain.value_objects import (
    DEVICE_PROFILES,
    DeviceProfile,
    PageItem,
    ProcessOptions,
    VolumeArtifact,
)

_CONTAINER_XML = """<?xml version="1.0" encoding="UTF-8"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles>
    <rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>
  </rootfiles>
</container>
"""

_STYLE_CSS = """@page {
  margin: 0;
}
html, body {
  margin: 0;
  padding: 0;
  border: 0;
  text-align: center;
}
div.page {
  margin: 0;
  padding: 0;
  text-align: center;
}
img.manga-img {
  display: block;
  margin: 0 auto;
  padding: 0;
  border: 0;
  max-width: 100%;
  height: auto;
}
div.colophon {
  padding: 2em 1.2em;
  text-align: left;
  line-height: 1.7;
}
div.colophon h1 {
  font-size: 1.3em;
  margin-bottom: 0.8em;
}
div.colophon p {
  font-size: 0.9em;
  margin: 0.4em 0;
}
"""


def _render_cover_xhtml(title: str, img_filename: str, width: int, height: int) -> str:
    esc_title = xml_text(title, fallback="Cover")
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        "<!DOCTYPE html>\n"
        '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="zh" lang="zh">\n'
        "<head>\n"
        '  <meta charset="utf-8"/>\n'
        f"  <title>{esc_title}</title>\n"
        '  <link rel="stylesheet" type="text/css" href="../style.css"/>\n'
        "</head>\n"
        "<body>\n"
        '  <div class="page">\n'
        f'    <img class="manga-img" src="../Images/{img_filename}" alt="{esc_title}"/>\n'
        "  </div>\n"
        "</body>\n"
        "</html>\n"
    )


def _render_page_xhtml(page_num: int, img_filename: str) -> str:
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        "<!DOCTYPE html>\n"
        '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="zh" lang="zh">\n'
        "<head>\n"
        '  <meta charset="utf-8"/>\n'
        f"  <title>Page {page_num}</title>\n"
        '  <link rel="stylesheet" type="text/css" href="../style.css"/>\n'
        "</head>\n"
        "<body>\n"
        '  <div class="page">\n'
        f'    <img class="manga-img" src="../Images/{img_filename}" alt="Page {page_num}"/>\n'
        "  </div>\n"
        "</body>\n"
        "</html>\n"
    )


def _render_colophon_xhtml(title: str, author: str, page_count: int) -> str:
    esc_title = xml_text(title, fallback="未命名漫画")
    esc_author = xml_text(author, fallback="KindleHelper")
    now_str = dt.datetime.now().strftime("%Y-%m-%d")
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        "<!DOCTYPE html>\n"
        '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="zh" lang="zh">\n'
        "<head>\n"
        '  <meta charset="utf-8"/>\n'
        f"  <title>{esc_title} - 书籍信息</title>\n"
        '  <link rel="stylesheet" type="text/css" href="../style.css"/>\n'
        "</head>\n"
        "<body>\n"
        '  <div class="colophon">\n'
        f"    <h1>{esc_title}</h1>\n"
        f"    <p>整理制作：{esc_author}</p>\n"
        f"    <p>正文页数：共 {page_count} 页</p>\n"
        f"    <p>生成日期：{now_str}</p>\n"
        "    <p>本书已由 KindleHelper 针对 Kindle 墨水屏完成自动切边、分辨率适配与清晰度优化。</p>\n"
        "  </div>\n"
        "</body>\n"
        "</html>\n"
    )


def _render_nav_xhtml(title: str, content_page_count: int) -> str:
    esc_title = xml_text(title, fallback="未命名漫画")
    toc_items = ['      <li><a href="Text/cover.xhtml">封面</a></li>']
    if content_page_count > 1:
        toc_items.append(f'      <li><a href="Text/p00002.xhtml">{esc_title}</a></li>')
        step = max(25, content_page_count // 8)
        for p in range(step, content_page_count + 1, step):
            if p == 2:
                continue
            toc_items.append(f'      <li><a href="Text/p{p:05d}.xhtml">第 {p} 页</a></li>')
    else:
        toc_items.append(f'      <li><a href="Text/colophon.xhtml">{esc_title}</a></li>')

    start_href = "Text/p00002.xhtml" if content_page_count > 1 else "Text/colophon.xhtml"
    toc_html = "\n".join(toc_items)
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        "<!DOCTYPE html>\n"
        '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="zh" lang="zh">\n'
        "<head>\n"
        '  <meta charset="utf-8"/>\n'
        f"  <title>{esc_title}</title>\n"
        "</head>\n"
        "<body>\n"
        '  <nav epub:type="toc" id="toc">\n'
        f"    <h1>{esc_title}</h1>\n"
        "    <ol>\n"
        f"{toc_html}\n"
        "    </ol>\n"
        "  </nav>\n"
        '  <nav epub:type="landmarks" id="landmarks" hidden="hidden">\n'
        "    <h2>导览</h2>\n"
        "    <ol>\n"
        '      <li><a epub:type="cover" href="Text/cover.xhtml">封面</a></li>\n'
        f'      <li><a epub:type="bodymatter" href="{start_href}">正文</a></li>\n'
        "    </ol>\n"
        "  </nav>\n"
        "</body>\n"
        "</html>\n"
    )


def _render_toc_ncx(book_uid: str, title: str, content_page_count: int) -> str:
    esc_title = xml_text(title, fallback="未命名漫画")
    nav_points = [
        '    <navPoint id="navPoint-1" playOrder="1">\n'
        "      <navLabel><text>封面</text></navLabel>\n"
        '      <content src="Text/cover.xhtml"/>\n'
        "    </navPoint>"
    ]
    order = 2
    if content_page_count > 1:
        nav_points.append(
            f'    <navPoint id="navPoint-{order}" playOrder="{order}">\n'
            f"      <navLabel><text>{esc_title}</text></navLabel>\n"
            '      <content src="Text/p00002.xhtml"/>\n'
            "    </navPoint>"
        )
        order += 1
        step = max(25, content_page_count // 8)
        for p in range(step, content_page_count + 1, step):
            if p == 2:
                continue
            nav_points.append(
                f'    <navPoint id="navPoint-{order}" playOrder="{order}">\n'
                f"      <navLabel><text>第 {p} 页</text></navLabel>\n"
                f'      <content src="Text/p{p:05d}.xhtml"/>\n'
                "    </navPoint>"
            )
            order += 1
    else:
        nav_points.append(
            f'    <navPoint id="navPoint-{order}" playOrder="{order}">\n'
            f"      <navLabel><text>{esc_title}</text></navLabel>\n"
            '      <content src="Text/colophon.xhtml"/>\n'
            "    </navPoint>"
        )

    nav_xml = "\n".join(nav_points)
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">\n'
        "  <head>\n"
        f'    <meta name="dtb:uid" content="{book_uid}"/>\n'
        '    <meta name="dtb:depth" content="1"/>\n'
        '    <meta name="dtb:totalPageCount" content="0"/>\n'
        '    <meta name="dtb:maxPageNumber" content="0"/>\n'
        "  </head>\n"
        f"  <docTitle><text>{esc_title}</text></docTitle>\n"
        "  <navMap>\n"
        f"{nav_xml}\n"
        "  </navMap>\n"
        "</ncx>\n"
    )


def _render_content_opf(
    book_uid: str,
    title: str,
    author: str,
    reading_direction: str,
    inner_pages_count: int,
) -> str:
    esc_title = xml_text(title, fallback="未命名漫画")
    esc_author = xml_text(author, fallback="KindleHelper")

    manifest_lines = [
        '    <item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>',
        '    <item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>',
        '    <item id="css" href="style.css" media-type="text/css"/>',
        '    <item id="cover-img" href="Images/cover.jpg" media-type="image/jpeg" properties="cover-image"/>',
        '    <item id="cover-page" href="Text/cover.xhtml" media-type="application/xhtml+xml"/>',
    ]
    spine_lines = [
        '    <itemref idref="cover-page"/>',
    ]

    for idx in range(2, inner_pages_count + 2):
        img_id = f"img_{idx:05d}"
        txt_id = f"txt_{idx:05d}"
        manifest_lines.append(
            f'    <item id="{img_id}" href="Images/p{idx:05d}.jpg" media-type="image/jpeg"/>'
        )
        manifest_lines.append(
            f'    <item id="{txt_id}" href="Text/p{idx:05d}.xhtml" media-type="application/xhtml+xml"/>'
        )
        spine_lines.append(f'    <itemref idref="{txt_id}"/>')

    manifest_lines.append(
        '    <item id="colophon" href="Text/colophon.xhtml" media-type="application/xhtml+xml"/>'
    )
    spine_lines.append('    <itemref idref="colophon"/>')

    manifest_xml = "\n".join(manifest_lines)
    spine_xml = "\n".join(spine_lines)
    now_utc = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    today = dt.datetime.now().strftime("%Y-%m-%d")

    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="uuid_id" xml:lang="zh">\n'
        '  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">\n'
        f'    <dc:identifier id="uuid_id">{book_uid}</dc:identifier>\n'
        f"    <dc:title>{esc_title}</dc:title>\n"
        f'    <dc:creator id="creator">{esc_author}</dc:creator>\n'
        '    <meta refines="#creator" property="role" scheme="marc:relators">aut</meta>\n'
        "    <dc:language>zh</dc:language>\n"
        f"    <dc:date>{today}</dc:date>\n"
        f'    <meta property="dcterms:modified">{now_utc}</meta>\n'
        '    <meta name="cover" content="cover-img"/>\n'
        "  </metadata>\n"
        "  <manifest>\n"
        f"{manifest_xml}\n"
        "  </manifest>\n"
        '  <spine toc="ncx">\n'
        f"{spine_xml}\n"
        "  </spine>\n"
        "</package>\n"
    )


def _encode_rgb_cover_jpeg(src_img_path: Path) -> tuple[bytes, int, int]:
    """Ensure cover.jpg is a crisp 3-channel baseline RGB JPEG meeting Amazon thumbnail size guidelines."""
    with Image.open(src_img_path) as im:
        rgb = im.convert("RGB")
        w, h = rgb.size
        if w > 0 and h > 0 and (min(w, h) < 625 or max(w, h) < 1000):
            needed = max(625 / min(w, h), 1000 / max(w, h))
            max_cap = min(2.0, 1448 / max(w, h))
            factor = min(needed, max_cap)
            if factor > 1.02:
                rgb = rgb.resize(
                    (max(1, int(round(w * factor))), max(1, int(round(h * factor)))),
                    Image.Resampling.LANCZOS,
                )
        buf = io.BytesIO()
        rgb.save(buf, format="JPEG", quality=88, optimize=True, progressive=False)
        return buf.getvalue(), rgb.width, rgb.height


def _write_single_epub(
    epub_path: Path,
    title: str,
    author: str,
    reading_direction: str,
    pages: list[PageItem],
    pages_dir: Path,
) -> int:
    epub_path.parent.mkdir(parents=True, exist_ok=True)
    book_uid = f"urn:uuid:{uuid.uuid4()}"

    cover_page = pages[0]
    inner_pages = pages[1:]
    cover_bytes, cover_w, cover_h = _encode_rgb_cover_jpeg(pages_dir / cover_page.filename)

    with zipfile.ZipFile(epub_path, "w") as zf:
        zf.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        zf.writestr("META-INF/container.xml", _CONTAINER_XML, compress_type=zipfile.ZIP_DEFLATED)
        zf.writestr("OEBPS/style.css", _STYLE_CSS, compress_type=zipfile.ZIP_DEFLATED)
        zf.writestr(
            "OEBPS/nav.xhtml",
            _render_nav_xhtml(title, len(pages)),
            compress_type=zipfile.ZIP_DEFLATED,
        )
        zf.writestr(
            "OEBPS/toc.ncx",
            _render_toc_ncx(book_uid, title, len(pages)),
            compress_type=zipfile.ZIP_DEFLATED,
        )
        zf.writestr(
            "OEBPS/content.opf",
            _render_content_opf(book_uid, title, author, reading_direction, len(inner_pages)),
            compress_type=zipfile.ZIP_DEFLATED,
        )

        zf.writestr("OEBPS/Images/cover.jpg", cover_bytes, compress_type=zipfile.ZIP_STORED)
        zf.writestr(
            "OEBPS/Text/cover.xhtml",
            _render_cover_xhtml(title, "cover.jpg", cover_w, cover_h),
            compress_type=zipfile.ZIP_DEFLATED,
        )

        for idx, page in enumerate(inner_pages, start=2):
            src_img = pages_dir / page.filename
            arc_img_name = f"p{idx:05d}.jpg"
            zf.write(src_img, f"OEBPS/Images/{arc_img_name}", compress_type=zipfile.ZIP_STORED)
            xhtml = _render_page_xhtml(idx, arc_img_name)
            zf.writestr(f"OEBPS/Text/p{idx:05d}.xhtml", xhtml, compress_type=zipfile.ZIP_DEFLATED)

        zf.writestr(
            "OEBPS/Text/colophon.xhtml",
            _render_colophon_xhtml(title, author, len(pages)),
            compress_type=zipfile.ZIP_DEFLATED,
        )

    return epub_path.stat().st_size


def _write_single_pdf(
    pdf_path: Path,
    title: str,
    author: str,
    profile: DeviceProfile,
    pages: list[PageItem],
    pages_dir: Path,
) -> int:
    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    doc = pymupdf.open()
    try:
        doc.set_metadata({"title": title, "author": author or "KindleHelper", "creator": "KindleHelper"})
        dpi = float(profile.ppi or 300)
        for page in pages:
            img_file = pages_dir / page.filename
            w_pt = (page.width / dpi) * 72.0
            h_pt = (page.height / dpi) * 72.0
            pdf_page = doc.new_page(width=w_pt, height=h_pt)
            pdf_page.insert_image(pdf_page.rect, filename=str(img_file))
        doc.save(str(pdf_path), garbage=3, deflate=True)
    finally:
        doc.close()
    return pdf_path.stat().st_size


def build_epub_volumes(
    book_title: str,
    author: str,
    pages: list[PageItem],
    pages_dir: Path,
    out_dir: Path,
    options: ProcessOptions,
) -> list[VolumeArtifact]:
    active_pages = [p for p in pages if p.included]
    if not active_pages:
        raise DomainValidationError("没有可打包的有效页面（请至少保留 1 张漫画页面）")

    profile = DEVICE_PROFILES.get(options.device_profile, DEVICE_PROFILES["kpw3"])
    fmt = options.output_format if options.output_format in ("epub", "pdf") else "epub"
    ext = ".pdf" if fmt == "pdf" else ".epub"
    effective_split_mb = options.max_volume_mb if options.split_mode == "split" else 0.0
    buckets = partition_pages_balanced(active_pages, effective_split_mb)
    total_vols = len(buckets)
    safe_base = sanitize_filename(book_title)
    out_dir.mkdir(parents=True, exist_ok=True)

    volumes: list[VolumeArtifact] = []
    for vol_idx, chunk in enumerate(buckets, start=1):
        if total_vols == 1:
            vol_title = book_title
            filename = f"{safe_base}{ext}"
        else:
            vol_title = f"{book_title} ({vol_idx}/{total_vols})"
            filename = f"{safe_base}_第{vol_idx}卷_共{total_vols}卷{ext}"

        out_file = out_dir / filename
        if fmt == "pdf":
            size_bytes = _write_single_pdf(
                pdf_path=out_file,
                title=vol_title,
                author=author,
                profile=profile,
                pages=chunk,
                pages_dir=pages_dir,
            )
        else:
            size_bytes = _write_single_epub(
                epub_path=out_file,
                title=vol_title,
                author=author,
                reading_direction=options.reading_direction,
                pages=chunk,
                pages_dir=pages_dir,
            )

        volumes.append(
            VolumeArtifact(
                volume_index=vol_idx,
                total_volumes=total_vols,
                title=vol_title,
                filename=filename,
                file_path=str(out_file),
                size_bytes=size_bytes,
                page_count=len(chunk),
                send_status="pending",
            )
        )

    return volumes


def build_connectivity_test_epub(out_path: Path, profile: DeviceProfile | None = None) -> Path:
    """Create a tiny Send-to-Kindle-compliant EPUB 3.0 with dual cover tags for KPW3."""
    prof = profile or DEVICE_PROFILES["kpw3"]
    temp_dir = out_path.parent / f"_test_img_{uuid.uuid4().hex[:6]}"
    temp_dir.mkdir(parents=True, exist_ok=True)
    try:
        im = Image.new("RGB", (prof.width, prof.height), color=(250, 250, 250))
        draw = ImageDraw.Draw(im)
        draw.rectangle([48, 48, prof.width - 48, prof.height - 48], outline=(20, 20, 20), width=6)
        draw.rectangle([76, 76, prof.width - 76, prof.height - 76], outline=(120, 120, 120), width=2)

        font_large = None
        font_med = None
        for font_path in (
            r"C:\Windows\Fonts\msyh.ttc",
            r"C:\Windows\Fonts\simhei.ttf",
            r"C:\Windows\Fonts\arial.ttf",
        ):
            if Path(font_path).exists():
                try:
                    font_large = ImageFont.truetype(font_path, 52)
                    font_med = ImageFont.truetype(font_path, 34)
                    break
                except Exception:
                    continue
        if font_large is None:
            font_large = ImageFont.load_default()
            font_med = ImageFont.load_default()

        draw.text((130, 200), "KindleHelper", fill=(10, 10, 10), font=font_large)
        draw.text((130, 290), "封面与中文书名测试成功！", fill=(20, 20, 20), font=font_med)
        draw.line([(130, 360), (prof.width - 130, 360)], fill=(80, 80, 80), width=3)
        lines = [
            f"目标设备：{prof.id.upper()} ({prof.width} x {prof.height})",
            "格式标准：Send-to-Kindle 规范 EPUB 3.0（双封面）",
            "灰度模式：16 级墨水屏优化",
            f"发送时间：{dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
            "",
            "如果你在书架上看到了本页缩略图",
            "与中文书名，说明封面已完美生效！",
        ]
        y = 420
        for line in lines:
            draw.text((130, y), line, fill=(35, 35, 35), font=font_med)
            y += 64

        bar_y0, bar_y1 = prof.height - 260, prof.height - 170
        bar_x0, bar_x1 = 130, prof.width - 130
        step_w = (bar_x1 - bar_x0) / 16.0
        for i in range(16):
            shade = int(i * 255 / 15)
            x0 = int(bar_x0 + i * step_w)
            x1 = int(bar_x0 + (i + 1) * step_w)
            draw.rectangle([x0, bar_y0, x1, bar_y1], fill=(shade, shade, shade), outline=(40, 40, 40))

        img_file = temp_dir / "p00001.jpg"
        im.save(img_file, format="JPEG", quality=85, optimize=True, progressive=False)
        page = PageItem(
            index=1,
            page_id="p00001",
            source_name="connectivity_test",
            filename="p00001.jpg",
            width=prof.width,
            height=prof.height,
            size_bytes=img_file.stat().st_size,
            included=True,
        )
        _write_single_epub(
            epub_path=out_path,
            title="KindleHelper 封面测试",
            author="KindleHelper",
            reading_direction="ltr",
            pages=[page],
            pages_dir=temp_dir,
        )
        return out_path
    finally:
        for p in temp_dir.glob("*"):
            p.unlink(missing_ok=True)
        temp_dir.rmdir()


class EpubPdfPackager:
    """Concrete BookPackager adapter generating Send-to-Kindle EPUB 3.0 & KPW3 300-DPI PDF."""

    def build_volumes(
        self,
        book_title: str,
        author: str,
        pages: list[PageItem],
        pages_dir: Path,
        out_dir: Path,
        options: ProcessOptions,
    ) -> list[VolumeArtifact]:
        return build_epub_volumes(
            book_title=book_title,
            author=author,
            pages=pages,
            pages_dir=pages_dir,
            out_dir=out_dir,
            options=options,
        )

    def build_connectivity_test_book(
        self,
        out_path: Path,
        profile: DeviceProfile | None = None,
    ) -> Path:
        return build_connectivity_test_epub(out_path=out_path, profile=profile)
