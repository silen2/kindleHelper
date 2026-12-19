"""Backward-compatible facade re-exporting Infrastructure EPUB/PDF packager adapter."""
from .domain.services.book_naming import sanitize_filename
from .domain.services.volume_partitioner import partition_pages_balanced as _partition_pages_balanced
from .infrastructure.media.epub_pdf_packager import (
    EpubPdfPackager,
    build_connectivity_test_epub,
    build_epub_volumes,
)

__all__ = [
    "EpubPdfPackager",
    "_partition_pages_balanced",
    "build_connectivity_test_epub",
    "build_epub_volumes",
    "sanitize_filename",
]
