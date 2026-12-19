from __future__ import annotations

from pathlib import Path
from typing import Protocol

from ..value_objects import PreflightReport
from .config_repository import ConfigRepository


class PreflightChecker(Protocol):
    def check_app_dir_writable(self, app_dir: Path | None = None) -> tuple[bool, str]: ...

    def run_checks(
        self,
        config_repo: ConfigRepository,
        check_network: bool = True,
        app_dir: Path | None = None,
    ) -> PreflightReport: ...
