"""Backward-compatible facade re-exporting Infrastructure Pillow image optimizer adapter."""
from .infrastructure.media.pillow_image_optimizer import (
    PillowImageOptimizer,
    autofit_pages_to_target_mb,
    optimize_cover_image,
    process_images_for_kindle,
    slice_webtoon_strip,
    smart_auto_crop,
)

__all__ = [
    "PillowImageOptimizer",
    "autofit_pages_to_target_mb",
    "optimize_cover_image",
    "process_images_for_kindle",
    "slice_webtoon_strip",
    "smart_auto_crop",
]
