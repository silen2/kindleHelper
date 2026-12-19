"""Backward-compatible facade re-exporting Infrastructure paths and JsonConfigRepository."""
from .domain.value_objects import SMTP_PRESETS
from .infrastructure.paths import APP_DIR, BASE_DIR, CONFIG_PATH, DATA_DIR, JOBS_DIR, OUTPUT_DIR, RESOURCE_DIR
from .infrastructure.persistence.dpapi_cipher import (
    dpapi_protect as _dpapi_protect,
    dpapi_unprotect as _dpapi_unprotect,
    mask_secret as _mask_secret,
)
from .infrastructure.persistence.json_config_repo import JsonConfigRepository as ConfigStore

__all__ = [
    "APP_DIR",
    "BASE_DIR",
    "CONFIG_PATH",
    "ConfigStore",
    "DATA_DIR",
    "JOBS_DIR",
    "OUTPUT_DIR",
    "RESOURCE_DIR",
    "SMTP_PRESETS",
    "_dpapi_protect",
    "_dpapi_unprotect",
    "_mask_secret",
]
