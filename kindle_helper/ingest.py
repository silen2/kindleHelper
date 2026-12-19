"""Backward-compatible facade re-exporting Infrastructure archive/PDF ingestion adapter."""
from .domain.value_objects import ExtractedImage
from .infrastructure.media.archive_pdf_ingestor import (
    IMAGE_EXTENSIONS,
    JUNK_DIRS,
    JUNK_EXTENSIONS,
    JUNK_NAMES,
    MAX_NESTED_DEPTH,
    ArchivePdfIngestor,
    detect_file_type,
    find_external_extractor as _find_external_extractor,
    ingest_inputs,
    is_junk_relpath,
)

__all__ = [
    "ArchivePdfIngestor",
    "ExtractedImage",
    "IMAGE_EXTENSIONS",
    "JUNK_DIRS",
    "JUNK_EXTENSIONS",
    "JUNK_NAMES",
    "MAX_NESTED_DEPTH",
    "_find_external_extractor",
    "detect_file_type",
    "ingest_inputs",
    "is_junk_relpath",
]
