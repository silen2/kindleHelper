from __future__ import annotations

from pathlib import Path
from typing import Protocol

from ..value_objects import DeviceProfile, PageItem, ProcessOptions, VolumeArtifact


class BookPackager(Protocol):
    def build_volumes(
        self,
        book_title: str,
        author: str,
        pages: list[PageItem],
        pages_dir: Path,
        out_dir: Path,
        options: ProcessOptions,
    ) -> list[VolumeArtifact]: ...

    def build_connectivity_test_book(
        self,
        out_path: Path,
        profile: DeviceProfile | None = None,
    ) -> Path: ...
