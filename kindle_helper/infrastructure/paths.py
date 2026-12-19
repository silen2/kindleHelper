from __future__ import annotations

import sys
from pathlib import Path

if getattr(sys, "frozen", False):
    # Bundled read-only resources (web/, assets/) live under _MEIPASS; portable data/ & output/ stay beside the EXE
    RESOURCE_DIR = Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
    APP_DIR = Path(sys.executable).resolve().parent
else:
    RESOURCE_DIR = Path(__file__).resolve().parent.parent.parent
    APP_DIR = RESOURCE_DIR

BASE_DIR = APP_DIR
DATA_DIR = APP_DIR / "data"
OUTPUT_DIR = APP_DIR / "output"
JOBS_DIR = DATA_DIR / "jobs"
CONFIG_PATH = DATA_DIR / "config.json"
WEB_DIR = RESOURCE_DIR / "web"
