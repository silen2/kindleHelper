from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, Optional

from ..domain.value_objects import OutputFormat, ProcessOptions, ReadingDirection, SplitMode


@dataclass(frozen=True)
class CreateJobCommand:
    input_paths: list[Path]
    book_title: Optional[str] = None
    author: str = "KindleHelper"
    options: Optional[ProcessOptions] = None
    cleanup_upload_dir: Optional[Path] = None


@dataclass(frozen=True)
class RepackJobCommand:
    job_id: str
    included_page_ids: Optional[list[str]] = None
    book_title: Optional[str] = None
    reading_direction: Optional[ReadingDirection] = None
    max_volume_mb: Optional[float] = None
    output_format: Optional[OutputFormat] = None
    split_mode: Optional[SplitMode] = None
    cover_page_id: Optional[str] = None


@dataclass(frozen=True)
class SetCustomCoverCommand:
    job_id: str
    image_path: Path
    source_name: str = "custom_cover.jpg"


@dataclass(frozen=True)
class SendJobCommand:
    job_id: str
    volume_indices: Optional[list[int]] = None


@dataclass(frozen=True)
class BatchCreateCommand:
    paths: list[Path]
    book_title: Optional[str] = None
    author: str = "KindleHelper"
    batch_mode: Literal["separate", "merge"] = "separate"
    options: ProcessOptions = field(default_factory=ProcessOptions)
