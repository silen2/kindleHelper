from __future__ import annotations

from pathlib import Path
from typing import Callable, Optional, Protocol

from ..value_objects import DeviceProfile, ExtractedImage, PageItem, ProcessOptions


class ImageOptimizer(Protocol):
    def optimize_pages(
        self,
        extracted: list[ExtractedImage],
        pages_dir: Path,
        options: ProcessOptions,
        progress_cb: Optional[Callable[[int, int, str], None]] = None,
    ) -> tuple[list[PageItem], list[str]]: ...

    def save_custom_cover(
        self,
        src_image_path: Path,
        dest_file: Path,
        profile: DeviceProfile,
    ) -> tuple[int, int, int]:
        """Optimize src_image_path as a clean RGB cover JPEG at dest_file. Returns (width, height, size_bytes)."""
        ...

    def autofit_pages(
        self,
        pages: list[PageItem],
        pages_dir: Path,
        target_mb: float,
        progress_cb: Optional[Callable[[str], None]] = None,
    ) -> Optional[str]: ...
