from __future__ import annotations

import io
from pathlib import Path
from typing import Callable, Optional

import numpy as np
from PIL import Image, ImageFilter, ImageOps

from ...domain.exceptions import DomainValidationError
from ...domain.value_objects import (
    DEVICE_PROFILES,
    DeviceProfile,
    ExtractedImage,
    PageItem,
    ProcessOptions,
)

# Precomputed gamma LUT (gamma ~ 1.12 darkens fine ink lines gently for E-Ink Carta screens)
_EINK_GAMMA = 1.12
_GAMMA_LUT = [min(255, max(0, int(((i / 255.0) ** _EINK_GAMMA) * 255.0 + 0.5))) for i in range(256)]


def _normalize_to_rgb(im: Image.Image) -> Image.Image:
    """Fix EXIF orientation, flatten transparent PNGs onto pure white, and normalize color mode."""
    im = ImageOps.exif_transpose(im)

    if im.mode == "P":
        if "transparency" in im.info:
            im = im.convert("RGBA")
        else:
            im = im.convert("RGB")

    if im.mode in ("RGBA", "LA", "PA"):
        rgba = im.convert("RGBA")
        white_bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        composited = Image.alpha_composite(white_bg, rgba)
        return composited.convert("RGB")

    if im.mode in ("I;16", "I;16L", "I;16B", "I", "F"):
        arr = np.asarray(im, dtype=np.float32)
        max_val = float(arr.max()) if arr.size else 1.0
        if max_val > 255.0:
            arr = (arr / max_val) * 255.0
        arr = np.clip(arr, 0, 255).astype(np.uint8)
        return Image.fromarray(arr, mode="L").convert("RGB")

    if im.mode != "RGB":
        return im.convert("RGB")
    return im


def smart_auto_crop(im: Image.Image) -> Image.Image:
    """Trim uniform white or black outer scan margins safely without over-cropping."""
    w, h = im.size
    if w < 64 or h < 64:
        return im

    gray = np.asarray(im.convert("L"), dtype=np.uint8)
    border_pixels = np.concatenate([gray[0, :], gray[-1, :], gray[:, 0], gray[:, -1]])
    median_border = float(np.median(border_pixels))

    if median_border >= 228:
        content_mask = gray < 236
    elif median_border <= 24:
        content_mask = gray > 24
    else:
        return im

    row_ratio = content_mask.mean(axis=1)
    col_ratio = content_mask.mean(axis=0)
    active_rows = np.flatnonzero(row_ratio > 0.012)
    active_cols = np.flatnonzero(col_ratio > 0.012)

    if active_rows.size == 0 or active_cols.size == 0:
        return im

    top = int(active_rows[0])
    bottom = int(active_rows[-1]) + 1
    left = int(active_cols[0])
    right = int(active_cols[-1]) + 1

    pad_x = max(4, int(w * 0.006))
    pad_y = max(4, int(h * 0.006))
    left = max(0, left - pad_x)
    top = max(0, top - pad_y)
    right = min(w, right + pad_x)
    bottom = min(h, bottom + pad_y)

    new_w = right - left
    new_h = bottom - top

    if new_w < int(w * 0.40) or new_h < int(h * 0.40):
        return im
    if (w - new_w) < w * 0.015 and (h - new_h) < h * 0.015:
        return im

    return im.crop((left, top, right, bottom))


def slice_webtoon_strip(im: Image.Image, target_w: int, target_h: int) -> list[Image.Image]:
    """Slice an ultra-tall vertical webtoon image along low-variance blank panel gutters."""
    w, h = im.size
    aspect = target_h / max(target_w, 1)
    ideal_h = max(int(w * aspect), 300)
    if h <= int(ideal_h * 1.25):
        return [im]

    gray = np.asarray(im.convert("L"), dtype=np.float32)
    row_std = gray.std(axis=1)
    row_mean = gray.mean(axis=1)
    row_diff = np.abs(np.diff(row_mean, prepend=row_mean[0]))
    row_energy = row_std + row_diff * 0.5

    slices: list[Image.Image] = []
    y = 0
    while y < h:
        remaining = h - y
        if remaining <= int(ideal_h * 1.18):
            chunk = im.crop((0, y, w, h))
            if remaining >= int(ideal_h * 0.12) or float(row_std[y:h].mean()) > 4.0:
                slices.append(chunk)
            break

        search_lo = min(h - 1, y + int(ideal_h * 0.68))
        search_hi = min(h - 1, y + int(ideal_h * 1.08))
        if search_hi <= search_lo:
            cut_y = min(h, y + ideal_h)
        else:
            window = row_energy[search_lo : search_hi + 1]
            flat_indices = np.flatnonzero(window < 4.5)
            target_offset = min(len(window) - 1, max(0, (y + ideal_h) - search_lo))
            if flat_indices.size > 0:
                best_rel = int(flat_indices[np.argmin(np.abs(flat_indices - target_offset))])
            else:
                best_rel = int(np.argmin(window))
            cut_y = search_lo + best_rel

        if cut_y <= y + 64:
            cut_y = min(h, y + ideal_h)

        chunk = im.crop((0, y, w, cut_y))
        if (cut_y - y) >= int(ideal_h * 0.12) or float(row_std[y:cut_y].mean()) > 4.0:
            slices.append(chunk)
        y = cut_y

    return slices or [im]


def _handle_layout(
    im: Image.Image,
    profile: DeviceProfile,
    options: ProcessOptions,
) -> list[tuple[Image.Image, str]]:
    w, h = im.size
    if options.webtoon_split and (h / max(w, 1)) >= 2.5:
        parts = slice_webtoon_strip(im, profile.width, profile.height)
        total = len(parts)
        if total > 1:
            return [(part, f"条漫切页 {i + 1}/{total}") for i, part in enumerate(parts)]
        return [(im, "")]

    if (w / max(h, 1)) >= 1.15:
        if options.spread_mode == "split":
            mid = w // 2
            left_img = im.crop((0, 0, mid, h))
            right_img = im.crop((mid, 0, w, h))
            if options.reading_direction == "rtl":
                return [(right_img, "跨页拆分-右"), (left_img, "跨页拆分-左")]
            return [(left_img, "跨页拆分-左"), (right_img, "跨页拆分-右")]
        if options.spread_mode == "rotate":
            return [(im.transpose(Image.Transpose.ROTATE_270), "跨页横屏旋转")]

    return [(im, "")]


def optimize_cover_image(im: Image.Image, profile: DeviceProfile) -> Image.Image:
    """Keep the book cover intact in full-color RGB (no spread split, no destructive auto-crop)."""
    rgb = _normalize_to_rgb(im)
    w, h = rgb.size
    max_w, max_h = profile.width, profile.height
    if w > max_w or h > max_h:
        scale = min(max_w / w, max_h / h)
        new_w = max(1, int(round(w * scale)))
        new_h = max(1, int(round(h * scale)))
        rgb = rgb.resize((new_w, new_h), Image.Resampling.LANCZOS)
    return rgb


def _optimize_single_page(
    im: Image.Image,
    profile: DeviceProfile,
    options: ProcessOptions,
) -> Image.Image:
    if options.auto_crop:
        im = smart_auto_crop(im)

    w, h = im.size
    max_w, max_h = profile.width, profile.height
    if w > max_w or h > max_h:
        scale = min(max_w / w, max_h / h)
        new_w = max(1, int(round(w * scale)))
        new_h = max(1, int(round(h * scale)))
        im = im.resize((new_w, new_h), Image.Resampling.LANCZOS)

    if options.grayscale:
        im = im.convert("L")
        if options.enhance_contrast:
            im = ImageOps.autocontrast(im, cutoff=(0.4, 0.4))
            im = im.point(_GAMMA_LUT)
            im = im.filter(ImageFilter.UnsharpMask(radius=0.8, percent=55, threshold=3))
    else:
        im = im.convert("RGB")
        if options.enhance_contrast:
            im = ImageOps.autocontrast(im, cutoff=(0.3, 0.3))
            im = im.filter(ImageFilter.UnsharpMask(radius=0.7, percent=40, threshold=3))

    return im


def process_images_for_kindle(
    extracted: list[ExtractedImage],
    pages_dir: Path,
    options: ProcessOptions,
    progress_cb: Optional[Callable[[int, int, str], None]] = None,
) -> tuple[list[PageItem], list[str]]:
    """Optimize all extracted manga images for the target Kindle profile (default KPW3)."""
    pages_dir.mkdir(parents=True, exist_ok=True)
    profile = DEVICE_PROFILES.get(options.device_profile, DEVICE_PROFILES["kpw3"])

    pages: list[PageItem] = []
    corrupted: list[str] = []
    total_src = len(extracted)
    page_counter = 0

    for src_idx, item in enumerate(extracted):
        if progress_cb:
            progress_cb(src_idx + 1, total_src, f"正在优化第 {src_idx + 1}/{total_src} 张源图")

        try:
            with Image.open(item.file_path) as raw_im:
                raw_im.load()
                rgb_im = _normalize_to_rgb(raw_im)
        except Exception:
            corrupted.append(item.logical_path)
            continue

        if page_counter == 0:
            # Keep the archive's 1st image intact as a full-color RGB Kindle cover (never split/slice)
            optimized = optimize_cover_image(rgb_im, profile)
            page_counter += 1
            page_id = f"p{page_counter:05d}"
            filename = f"{page_id}.jpg"
            out_path = pages_dir / filename
            cover_q = max(options.jpeg_quality, 86)
            optimized.save(
                out_path,
                format="JPEG",
                quality=cover_q,
                optimize=True,
                progressive=False,
            )
            notes = [n for n in ("默认封面", item.origin_note) if n]
            pages.append(
                PageItem(
                    index=page_counter,
                    page_id=page_id,
                    source_name=item.logical_path,
                    filename=filename,
                    width=optimized.width,
                    height=optimized.height,
                    size_bytes=out_path.stat().st_size,
                    included=True,
                    note=" · ".join(notes),
                )
            )
            continue

        sub_images = _handle_layout(rgb_im, profile, options)
        for sub_im, layout_note in sub_images:
            optimized = _optimize_single_page(sub_im, profile, options)
            page_counter += 1
            page_id = f"p{page_counter:05d}"
            filename = f"{page_id}.jpg"
            out_path = pages_dir / filename
            optimized.save(
                out_path,
                format="JPEG",
                quality=options.jpeg_quality,
                optimize=True,
                progressive=False,
            )
            notes = [n for n in (item.origin_note, layout_note) if n]
            pages.append(
                PageItem(
                    index=page_counter,
                    page_id=page_id,
                    source_name=item.logical_path,
                    filename=filename,
                    width=optimized.width,
                    height=optimized.height,
                    size_bytes=out_path.stat().st_size,
                    included=True,
                    note=" · ".join(notes),
                )
            )

    return pages, corrupted


def autofit_pages_to_target_mb(
    pages: list[PageItem],
    pages_dir: Path,
    target_mb: float,
    progress_cb: Optional[Callable[[str], None]] = None,
) -> Optional[str]:
    """Adaptively re-encode pages in-place so the complete single book fits under target_mb for email."""
    active = [p for p in pages if p.included]
    if not active or target_mb <= 0:
        return None

    target_bytes = int(target_mb * 1024 * 1024 * 0.94)
    current_bytes = sum(p.size_bytes for p in active)
    if current_bytes <= target_bytes:
        return None

    preserve_cover = len(active) > 1 and active[0].size_bytes <= int(target_bytes * 0.25)
    cover_bytes = active[0].size_bytes if preserve_cover else 0
    compressible = active[1:] if preserve_cover else active
    inner_target_bytes = max(256 * 1024, target_bytes - cover_bytes)
    inner_current_bytes = max(1, sum(p.size_bytes for p in compressible))

    tiers: list[tuple[int, float]] = [
        (72, 1.0),
        (65, 1.0),
        (58, 1.0),
        (52, 1.0),
        (54, 0.85),
        (50, 0.75),
        (46, 0.68),
    ]

    sample_step = max(1, len(compressible) // 14)
    samples = compressible[::sample_step][:14]
    sample_orig = max(1, sum(p.size_bytes for p in samples))

    chosen_q, chosen_scale = tiers[-1]
    for q, scale in tiers:
        sample_new = 0
        for p in samples:
            with Image.open(pages_dir / p.filename) as im:
                if scale < 1.0:
                    nw = max(1, int(round(im.width * scale)))
                    nh = max(1, int(round(im.height * scale)))
                    im = im.resize((nw, nh), Image.Resampling.LANCZOS)
                buf = io.BytesIO()
                im.save(buf, format="JPEG", quality=q, optimize=True, progressive=False)
                sample_new += len(buf.getvalue())
        est_inner = inner_current_bytes * (sample_new / sample_orig)
        if est_inner <= inner_target_bytes:
            chosen_q, chosen_scale = q, scale
            break

    if progress_cb:
        scale_txt = f" · 分辨率 {int(chosen_scale * 100)}%" if chosen_scale < 1.0 else ""
        progress_cb(
            f"整本为 {current_bytes / 1024 / 1024:.1f} MB，正在自适应瘦身（画质 {chosen_q}{scale_txt}，保留高清封面）..."
        )

    for p in compressible:
        fpath = pages_dir / p.filename
        with Image.open(fpath) as im:
            im.load()
            out_im = im
            if chosen_scale < 1.0:
                nw = max(1, int(round(im.width * chosen_scale)))
                nh = max(1, int(round(im.height * chosen_scale)))
                out_im = im.resize((nw, nh), Image.Resampling.LANCZOS)
            out_im.save(fpath, format="JPEG", quality=chosen_q, optimize=True, progressive=False)
            p.width = out_im.width
            p.height = out_im.height
            p.size_bytes = fpath.stat().st_size

    new_bytes = sum(p.size_bytes for p in active)
    scale_note = f"、缩放至 {int(chosen_scale * 100)}%" if chosen_scale < 1.0 else ""
    if new_bytes <= int(target_mb * 1024 * 1024):
        return (
            f"已启用整本不分卷智能瘦身（画质调至 {chosen_q}{scale_note}）："
            f"{current_bytes / 1024 / 1024:.1f} MB → {new_bytes / 1024 / 1024:.1f} MB，可完整单本通过邮件推送。"
        )
    return (
        f"整本页数较多，经自适应瘦身（画质 {chosen_q}{scale_note}）后仍为 {new_bytes / 1024 / 1024:.1f} MB；"
        "已保留完整单本不分卷，若邮件超限可点右上角「网页传书 ↗」直接拖入（支持 200 MB）。"
    )


class PillowImageOptimizer:
    """Concrete ImageOptimizer adapter backed by Pillow + NumPy."""

    def optimize_pages(
        self,
        extracted: list[ExtractedImage],
        pages_dir: Path,
        options: ProcessOptions,
        progress_cb: Optional[Callable[[int, int, str], None]] = None,
    ) -> tuple[list[PageItem], list[str]]:
        return process_images_for_kindle(
            extracted=extracted,
            pages_dir=pages_dir,
            options=options,
            progress_cb=progress_cb,
        )

    def save_custom_cover(
        self,
        src_image_path: Path,
        dest_file: Path,
        profile: DeviceProfile,
    ) -> tuple[int, int, int]:
        dest_file.parent.mkdir(parents=True, exist_ok=True)
        try:
            with Image.open(src_image_path) as raw_im:
                raw_im.load()
                cover_im = optimize_cover_image(raw_im, profile)
        except Exception as exc:
            raise DomainValidationError(f"无法读取所选封面图片：{exc}") from exc

        cover_im.save(dest_file, format="JPEG", quality=88, optimize=True, progressive=False)
        return cover_im.width, cover_im.height, dest_file.stat().st_size

    def autofit_pages(
        self,
        pages: list[PageItem],
        pages_dir: Path,
        target_mb: float,
        progress_cb: Optional[Callable[[str], None]] = None,
    ) -> Optional[str]:
        return autofit_pages_to_target_mb(
            pages=pages,
            pages_dir=pages_dir,
            target_mb=target_mb,
            progress_cb=progress_cb,
        )
