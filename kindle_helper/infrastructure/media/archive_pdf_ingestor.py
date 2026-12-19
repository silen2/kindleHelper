from __future__ import annotations

import shutil
import subprocess
import tarfile
import uuid
import zipfile
from pathlib import Path
from typing import Callable, Optional

import py7zr
import pymupdf
from PIL import Image, ImageFile

from ...domain.services.natural_sorting import natural_sort_key
from ...domain.value_objects import CleanReport, ExtractedImage

# Allow Pillow to recover slightly truncated real-world manga scans cleanly
ImageFile.LOAD_TRUNCATED_IMAGES = True

IMAGE_EXTENSIONS = {
    ".png",
    ".jpg",
    ".jpeg",
    ".webp",
    ".bmp",
    ".gif",
    ".tif",
    ".tiff",
    ".jfif",
    ".avif",
    ".heic",
}

JUNK_NAMES = {
    ".ds_store",
    "thumbs.db",
    "desktop.ini",
    "ehthumbs.db",
    "icon\r",
}

JUNK_DIRS = {
    "__macosx",
    ".git",
    "@eadir",
    "$recycle.bin",
    "system volume information",
}

JUNK_EXTENSIONS = {
    ".txt",
    ".nfo",
    ".url",
    ".lnk",
    ".html",
    ".htm",
    ".css",
    ".js",
    ".xml",
    ".json",
    ".md",
    ".ini",
    ".db",
    ".sfv",
    ".md5",
    ".sha1",
    ".exe",
    ".bat",
    ".cmd",
    ".sh",
    ".ds_store",
    ".torrent",
    ".log",
}

MAX_NESTED_DEPTH = 3


def is_junk_relpath(rel_path: str) -> bool:
    normalized = rel_path.replace("\\", "/").strip("/")
    if not normalized:
        return True
    parts = [p for p in normalized.split("/") if p]
    for seg in parts[:-1]:
        low = seg.lower()
        if low in JUNK_DIRS or seg.startswith("."):
            return True
    leaf = parts[-1]
    leaf_low = leaf.lower()
    if leaf_low in JUNK_NAMES or leaf.startswith(".") or leaf.startswith("._"):
        return True
    ext = Path(leaf).suffix.lower()
    if ext in JUNK_EXTENSIONS:
        return True
    return False


def detect_file_type(path: Path) -> str:
    """Detect real file type via magic bytes first, then fallback to extension."""
    try:
        with path.open("rb") as f:
            head = f.read(1024)
    except OSError:
        return "unknown"

    if not head:
        return "empty"

    if b"%PDF-" in head[:1024]:
        return "pdf"
    if head.startswith((b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")):
        return "zip"
    if head.startswith((b"Rar!\x1a\x07\x00", b"Rar!\x1a\x07\x01\x00")):
        return "rar"
    if head.startswith(b"7z\xbc\xaf\x27\x1c"):
        return "7z"
    if head.startswith(b"\x1f\x8b"):
        return "tar"
    if len(head) >= 265 and head[257:262] == b"ustar":
        return "tar"

    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image"
    if head.startswith(b"\xff\xd8\xff"):
        return "image"
    if len(head) >= 12 and head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image"
    if head.startswith((b"GIF87a", b"GIF89a")):
        return "image"
    if head.startswith(b"BM"):
        return "image"
    if head.startswith((b"II*\x00", b"MM\x00*")):
        return "image"
    if len(head) >= 12 and head[4:8] == b"ftyp" and any(
        brand in head[8:20] for brand in (b"avif", b"avis", b"heic", b"heix", b"mif1")
    ):
        return "image"

    ext = path.suffix.lower()
    if ext in IMAGE_EXTENSIONS:
        return "image"
    if ext in {".zip", ".cbz"}:
        return "zip"
    if ext in {".rar", ".cbr"}:
        return "rar"
    if ext in {".7z", ".cb7"}:
        return "7z"
    if ext in {".tar", ".tgz", ".gz"}:
        return "tar"
    if ext == ".pdf":
        return "pdf"
    return "unknown"


def _decode_zip_filename(info: zipfile.ZipInfo) -> str:
    """Fix mojibake Chinese/Japanese filenames inside legacy GBK/Shift-JIS ZIP archives."""
    name = info.filename
    if info.flag_bits & 0x800:
        return name
    try:
        raw_bytes = name.encode("cp437")
    except UnicodeEncodeError:
        return name
    for enc in ("utf-8", "gb18030", "cp932", "big5"):
        try:
            return raw_bytes.decode(enc)
        except UnicodeDecodeError:
            continue
    return name


def _safe_extract_target(base_dir: Path, rel_path: str) -> Optional[Path]:
    parts = [p for p in rel_path.replace("\\", "/").split("/") if p not in ("", ".", "..")]
    if not parts:
        return None
    forbidden = '<>:"|?*'
    safe_parts = []
    for seg in parts:
        cleaned = "".join("_" if ch in forbidden else ch for ch in seg).rstrip(" .")
        if cleaned:
            safe_parts.append(cleaned)
    if not safe_parts:
        return None
    target = (base_dir.joinpath(*safe_parts)).resolve()
    base_resolved = base_dir.resolve()
    try:
        target.relative_to(base_resolved)
    except ValueError:
        return None
    return target


def find_external_extractor(kind: str) -> Optional[tuple[str, Path]]:
    """Locate bsdtar / 7z / UnRAR for RAR/fallback extraction on Windows."""
    if kind == "rar":
        candidates = [
            ("unrar", "UnRAR"),
            ("unrar", r"C:\Program Files\WinRAR\UnRAR.exe"),
            ("unrar", r"C:\Program Files (x86)\WinRAR\UnRAR.exe"),
            ("7z", "7z"),
            ("7z", r"C:\Program Files\7-Zip\7z.exe"),
            ("7z", r"C:\Program Files (x86)\7-Zip\7z.exe"),
            ("bsdtar", "tar"),
        ]
    else:
        candidates = [
            ("7z", "7z"),
            ("7z", r"C:\Program Files\7-Zip\7z.exe"),
            ("bsdtar", "tar"),
        ]
    for tool_type, exe in candidates:
        found = shutil.which(exe)
        if found:
            return tool_type, Path(found)
        p = Path(exe)
        if p.is_file():
            return tool_type, p
    return None


def _extract_archive_to_dir(
    archive_path: Path,
    kind: str,
    dest_dir: Path,
    skipped_out: Optional[list[str]] = None,
) -> list[tuple[Path, str]]:
    dest_dir.mkdir(parents=True, exist_ok=True)
    extracted: list[tuple[Path, str]] = []

    if kind == "zip":
        with zipfile.ZipFile(archive_path, "r") as zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                logical_rel = _decode_zip_filename(info).replace("\\", "/")
                if is_junk_relpath(logical_rel):
                    if skipped_out is not None:
                        skipped_out.append(logical_rel)
                    continue
                target = _safe_extract_target(dest_dir, logical_rel)
                if target is None:
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info, "r") as src, target.open("wb") as dst:
                    shutil.copyfileobj(src, dst)
                extracted.append((target, logical_rel))
        return extracted

    if kind == "7z":
        with py7zr.SevenZipFile(archive_path, mode="r") as sz:
            sz.extractall(path=dest_dir)
        base_resolved = dest_dir.resolve()
        for p in dest_dir.rglob("*"):
            if p.is_symlink() or not p.is_file():
                continue
            try:
                p.resolve().relative_to(base_resolved)
            except ValueError:
                continue
            rel = p.relative_to(dest_dir).as_posix()
            extracted.append((p, rel))
        return extracted

    if kind == "tar":
        with tarfile.open(archive_path, "r:*") as tf:
            for member in tf.getmembers():
                if not member.isfile():
                    continue
                logical_rel = member.name.replace("\\", "/")
                if is_junk_relpath(logical_rel):
                    if skipped_out is not None:
                        skipped_out.append(logical_rel)
                    continue
                target = _safe_extract_target(dest_dir, logical_rel)
                if target is None:
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                src = tf.extractfile(member)
                if src is None:
                    continue
                with src, target.open("wb") as dst:
                    shutil.copyfileobj(src, dst)
                extracted.append((target, logical_rel))
        return extracted

    if kind == "rar":
        tool = find_external_extractor("rar")
        if not tool:
            raise RuntimeError("系统未找到可用的 RAR 解压组件（UnRAR / 7-Zip / bsdtar）")
        tool_type, exe = tool
        if tool_type == "bsdtar":
            cmd = [str(exe), "-xf", str(archive_path), "-C", str(dest_dir)]
        elif tool_type == "7z":
            cmd = [str(exe), "x", "-y", f"-o{dest_dir}", str(archive_path)]
        else:
            cmd = [str(exe), "x", "-y", "-idq", str(archive_path), str(dest_dir) + "\\"]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        if res.returncode != 0:
            err_msg = (res.stderr or res.stdout or "").strip()
            raise RuntimeError(f"RAR 解压失败（可能加密或格式损坏）: {err_msg[:200]}")
        base_resolved = dest_dir.resolve()
        for p in dest_dir.rglob("*"):
            if p.is_symlink() or not p.is_file():
                continue
            try:
                p.resolve().relative_to(base_resolved)
            except ValueError:
                continue
            rel = p.relative_to(dest_dir).as_posix()
            extracted.append((p, rel))
        return extracted

    raise RuntimeError(f"不支持的压缩格式: {kind}")


def _extract_pdf_pages(
    pdf_path: Path,
    dest_dir: Path,
    logical_prefix: str,
    pdf_dpi: int,
    report: CleanReport,
) -> list[ExtractedImage]:
    dest_dir.mkdir(parents=True, exist_ok=True)
    results: list[ExtractedImage] = []
    doc = pymupdf.open(pdf_path)
    try:
        if doc.needs_pass and not doc.authenticate(""):
            report.corrupted_files.append(f"{pdf_path.name}（PDF 已设置密码保护）")
            return results

        for idx in range(len(doc)):
            page = doc[idx]
            page_num = idx + 1
            page_area = abs(page.rect.width * page.rect.height) or 1.0
            images = page.get_images(full=True)
            text_len = len(page.get_text("text").strip())

            extracted_native = False
            if len(images) == 1 and text_len < 25 and page.rotation == 0:
                xref = images[0][0]
                smask = images[0][1]
                if smask == 0:
                    try:
                        rects = page.get_image_rects(xref)
                        covered = sum(abs(r.width * r.height) for r in rects)
                        if covered / page_area >= 0.80:
                            info = doc.extract_image(xref)
                            img_bytes = info.get("image")
                            ext = info.get("ext", "png")
                            if img_bytes and ext.lower() in {"png", "jpg", "jpeg", "webp", "bmp", "tif", "tiff"}:
                                out_file = dest_dir / f"page_{page_num:05d}.{ext}"
                                out_file.write_bytes(img_bytes)
                                results.append(
                                    ExtractedImage(
                                        file_path=out_file,
                                        logical_path=f"{logical_prefix}/page_{page_num:05d}.{ext}",
                                        origin_note="PDF 原图直抽",
                                    )
                                )
                                extracted_native = True
                    except Exception:
                        extracted_native = False

            if not extracted_native:
                max_side_pt = max(page.rect.width, page.rect.height, 1.0)
                effective_dpi = min(float(pdf_dpi), (3400.0 * 72.0) / max_side_pt)
                effective_dpi = max(effective_dpi, 120.0)
                pix = page.get_pixmap(dpi=int(effective_dpi), alpha=False)
                out_file = dest_dir / f"page_{page_num:05d}.png"
                pix.save(str(out_file))
                results.append(
                    ExtractedImage(
                        file_path=out_file,
                        logical_path=f"{logical_prefix}/page_{page_num:05d}.png",
                        origin_note="PDF 高清渲染",
                    )
                )
    finally:
        doc.close()
    return results


def _validate_image_file(path: Path) -> bool:
    try:
        with Image.open(path) as im:
            im.load()
            w, h = im.size
            return w >= 16 and h >= 16
    except Exception:
        return False


def ingest_inputs(
    input_paths: list[Path],
    work_dir: Path,
    pdf_dpi: int = 260,
    progress_cb: Optional[Callable[[str], None]] = None,
) -> tuple[list[ExtractedImage], CleanReport]:
    """Recursively inspect, unpack, clean, validate, and naturally sort all mixed comic inputs."""
    work_dir.mkdir(parents=True, exist_ok=True)
    report = CleanReport()
    collected: list[ExtractedImage] = []

    def _bump_format(fmt: str) -> None:
        report.detected_formats[fmt] = report.detected_formats.get(fmt, 0) + 1

    def _process_path(path: Path, logical_prefix: str, depth: int, count_size: bool) -> None:
        if not path.exists():
            report.warnings.append(f"文件不存在，已跳过: {path}")
            return

        if path.is_dir():
            children = sorted(path.iterdir(), key=lambda p: natural_sort_key(p.name))
            for child in children:
                rel = f"{logical_prefix}/{child.name}" if logical_prefix else child.name
                if is_junk_relpath(rel):
                    report.skipped_junk_files.append(rel)
                    continue
                _process_path(child, rel, depth, count_size=count_size)
            return

        if is_junk_relpath(logical_prefix or path.name):
            report.skipped_junk_files.append(logical_prefix or path.name)
            return

        if count_size:
            try:
                report.original_total_bytes += path.stat().st_size
            except OSError:
                pass

        kind = detect_file_type(path)
        if kind == "empty":
            report.skipped_junk_files.append(f"{logical_prefix or path.name}（空文件）")
            return

        if kind == "image":
            _bump_format("图片")
            if _validate_image_file(path):
                collected.append(
                    ExtractedImage(
                        file_path=path,
                        logical_path=logical_prefix or path.name,
                        origin_note="",
                    )
                )
            else:
                report.corrupted_files.append(logical_prefix or path.name)
            return

        if kind == "pdf":
            _bump_format("PDF")
            if progress_cb:
                progress_cb(f"正在拆解 PDF：{path.name}")
            pdf_dir = work_dir / f"pdf_{uuid.uuid4().hex[:8]}"
            prefix = logical_prefix or path.stem
            if prefix.lower().endswith(".pdf"):
                prefix = prefix[:-4]
            try:
                pages = _extract_pdf_pages(path, pdf_dir, prefix, pdf_dpi=pdf_dpi, report=report)
                collected.extend(pages)
            except Exception as exc:
                report.corrupted_files.append(f"{path.name}（PDF 解析失败: {exc}）")
            return

        if kind in {"zip", "rar", "7z", "tar"}:
            _bump_format(kind.upper())
            if depth >= MAX_NESTED_DEPTH:
                report.warnings.append(f"超过最大嵌套解压深度，跳过: {logical_prefix or path.name}")
                return
            if progress_cb:
                progress_cb(f"正在解压 {kind.upper()}：{path.name}")
            ext_low = path.suffix.lower()
            if (kind == "rar" and ext_low in {".zip", ".cbz"}) or (
                kind == "zip" and ext_low in {".rar", ".cbr"}
            ):
                report.warnings.append(f"已自动纠正伪装后缀：{path.name}（实际格式为 {kind.upper()}）")

            extract_dir = work_dir / f"arc_{uuid.uuid4().hex[:8]}"
            skipped_in_arc: list[str] = []
            try:
                items = _extract_archive_to_dir(path, kind, extract_dir, skipped_out=skipped_in_arc)
            except Exception as exc:
                report.corrupted_files.append(f"{path.name}（解压失败: {exc}）")
                return

            arc_prefix = logical_prefix or path.stem
            for suffix in (".zip", ".cbz", ".rar", ".cbr", ".7z", ".cb7", ".tar.gz", ".tgz", ".tar"):
                if arc_prefix.lower().endswith(suffix):
                    arc_prefix = arc_prefix[: -len(suffix)]
                    break

            for sk in skipped_in_arc:
                report.skipped_junk_files.append(f"{arc_prefix}/{sk}" if arc_prefix else sk)

            for extracted_file, rel in items:
                full_logical = f"{arc_prefix}/{rel}" if arc_prefix else rel
                if is_junk_relpath(rel):
                    report.skipped_junk_files.append(full_logical)
                    continue
                _process_path(extracted_file, full_logical, depth + 1, count_size=False)
            return

        report.skipped_junk_files.append(f"{logical_prefix or path.name}（未识别格式）")

    sorted_inputs = sorted(input_paths, key=lambda p: natural_sort_key(p.name))
    for p in sorted_inputs:
        report.input_files.append(p.name)
        _process_path(p, p.name, depth=0, count_size=True)

    collected.sort(key=lambda item: natural_sort_key(item.logical_path))
    report.extracted_raw_images = len(collected)
    return collected, report


class ArchivePdfIngestor:
    """Concrete ContentIngestor adapter handling ZIP/RAR/7Z/TAR/PDF/images."""

    def detect_file_type(self, path: Path) -> str:
        return detect_file_type(path)

    def ingest_inputs(
        self,
        input_paths: list[Path],
        work_dir: Path,
        pdf_dpi: int = 260,
        progress_cb: Optional[Callable[[str], None]] = None,
    ) -> tuple[list[ExtractedImage], CleanReport]:
        return ingest_inputs(
            input_paths=input_paths,
            work_dir=work_dir,
            pdf_dpi=pdf_dpi,
            progress_cb=progress_cb,
        )
