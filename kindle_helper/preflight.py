"""Backward-compatible facade re-exporting Infrastructure preflight checker adapter."""
from .domain.value_objects import CheckStatus, PreflightItem, PreflightReport
from .infrastructure.system.preflight_adapter import (
    WindowsPreflightChecker,
    check_app_dir_writable,
    run_preflight_checks,
)

__all__ = [
    "CheckStatus",
    "PreflightItem",
    "PreflightReport",
    "WindowsPreflightChecker",
    "check_app_dir_writable",
    "run_preflight_checks",
]
