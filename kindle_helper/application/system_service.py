from __future__ import annotations

from pathlib import Path
from typing import Any

from ..domain.ports.config_repository import ConfigRepository
from ..domain.ports.preflight_checker import PreflightChecker
from ..domain.value_objects import DEVICE_PROFILES, PreflightReport, SMTP_PRESETS


class SystemApplicationService:
    """Application Service for metadata discovery and startup environment preflight checks."""

    def __init__(
        self,
        config_repo: ConfigRepository,
        preflight_checker: PreflightChecker,
        output_dir: Path,
    ) -> None:
        self._config_repo = config_repo
        self._preflight_checker = preflight_checker
        self._output_dir = output_dir

    def get_meta(self) -> dict[str, Any]:
        return {
            "device_profiles": [p.model_dump() for p in DEVICE_PROFILES.values()],
            "smtp_presets": SMTP_PRESETS,
            "smtp": self._config_repo.get_smtp_public().model_dump(),
            "default_options": self._config_repo.get_default_options().model_dump(),
            "output_dir": str(self._output_dir),
        }

    def run_preflight(self, check_network: bool = True, app_dir: Path | None = None) -> PreflightReport:
        return self._preflight_checker.run_checks(
            config_repo=self._config_repo,
            check_network=check_network,
            app_dir=app_dir,
        )
