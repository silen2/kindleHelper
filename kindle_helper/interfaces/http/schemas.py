from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field

from ...domain.value_objects import OutputFormat, ProcessOptions, ReadingDirection, SplitMode


class FromPathsRequest(BaseModel):
    paths: list[str]
    book_title: Optional[str] = None
    author: str = "KindleHelper"
    batch_mode: Literal["separate", "merge"] = "separate"
    options: ProcessOptions = Field(default_factory=ProcessOptions)


class RepackRequest(BaseModel):
    included_page_ids: Optional[list[str]] = None
    book_title: Optional[str] = None
    reading_direction: Optional[ReadingDirection] = None
    max_volume_mb: Optional[float] = None
    output_format: Optional[OutputFormat] = None
    split_mode: Optional[SplitMode] = None
    cover_page_id: Optional[str] = None


class SendJobRequest(BaseModel):
    volume_indices: Optional[list[int]] = None
