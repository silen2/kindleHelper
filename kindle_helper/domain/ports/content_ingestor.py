from __future__ import annotations

from pathlib import Path
from typing import Callable, Optional, Protocol

from ..value_objects import CleanReport, ExtractedImage


class ContentIngestor(Protocol):
    def detect_file_type(self, path: Path) -> str: ...

    def ingest_inputs(
        self,
        input_paths: list[Path],
        work_dir: Path,
        pdf_dpi: int = 260,
        progress_cb: Optional[Callable[[str], None]] = None,
    ) -> tuple[list[ExtractedImage], CleanReport]: ...
