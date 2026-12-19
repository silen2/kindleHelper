"""Backward-compatible facade re-exporting Interfaces HTTP FastAPI app."""
from .infrastructure.paths import WEB_DIR
from .infrastructure.system.desktop_adapter import (
    open_path_in_explorer as _open_path_in_explorer,
    reveal_file_in_explorer as _reveal_file_in_explorer,
    run_native_dialog as _run_native_dialog,
)
from .interfaces.http.app import app, create_app
from .interfaces.http.schemas import FromPathsRequest, RepackRequest, SendJobRequest

__all__ = [
    "FromPathsRequest",
    "RepackRequest",
    "SendJobRequest",
    "WEB_DIR",
    "_open_path_in_explorer",
    "_reveal_file_in_explorer",
    "_run_native_dialog",
    "app",
    "create_app",
]
