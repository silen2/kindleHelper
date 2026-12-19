from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Optional

from pydantic import BaseModel, Field

JobStatus = Literal[
    "queued",
    "ingesting",
    "optimizing",
    "packaging",
    "ready",
    "sending",
    "completed",
    "failed",
]
VolumeSendStatus = Literal["pending", "sending", "sent", "failed"]
CheckStatus = Literal["ok", "warn", "error"]
MailProvider = Literal["qq", "163", "gmail", "custom"]
OutputFormat = Literal["epub", "pdf"]
ReadingDirection = Literal["rtl", "ltr"]
SpreadMode = Literal["split", "rotate", "keep"]
SplitMode = Literal["single_autofit", "single_keep", "split"]


class DeviceProfile(BaseModel):
    id: str
    name: str
    width: int
    height: int
    grayscale_default: bool = True
    ppi: int = 300


DEVICE_PROFILES: dict[str, DeviceProfile] = {
    "kpw3": DeviceProfile(
        id="kpw3",
        name="Kindle Paperwhite 3 (6寸 · 1072×1448 · 黑白)",
        width=1072,
        height=1448,
        grayscale_default=True,
        ppi=300,
    ),
    "basic": DeviceProfile(
        id="basic",
        name="Kindle Basic 2022/2024 (6寸 · 1072×1448 · 黑白)",
        width=1072,
        height=1448,
        grayscale_default=True,
        ppi=300,
    ),
    "kpw5": DeviceProfile(
        id="kpw5",
        name="Kindle Paperwhite 5 (6.8寸 · 1236×1648 · 黑白)",
        width=1236,
        height=1648,
        grayscale_default=True,
        ppi=300,
    ),
    "scribe": DeviceProfile(
        id="scribe",
        name="Kindle Scribe (10.2寸 · 1860×2480 · 黑白)",
        width=1860,
        height=2480,
        grayscale_default=True,
        ppi=300,
    ),
    "colorsoft": DeviceProfile(
        id="colorsoft",
        name="Kindle Colorsoft (7寸 · 1264×1680 · 彩屏)",
        width=1264,
        height=1680,
        grayscale_default=False,
        ppi=300,
    ),
}

SMTP_PRESETS: dict[str, dict[str, object]] = {
    "qq": {"smtp_host": "smtp.qq.com", "smtp_port": 465, "use_ssl": True},
    "163": {"smtp_host": "smtp.163.com", "smtp_port": 465, "use_ssl": True},
    "gmail": {"smtp_host": "smtp.gmail.com", "smtp_port": 465, "use_ssl": True},
    "custom": {"smtp_host": "", "smtp_port": 465, "use_ssl": True},
}


class ProcessOptions(BaseModel):
    device_profile: str = "kpw3"
    output_format: OutputFormat = "epub"
    reading_direction: ReadingDirection = "rtl"
    grayscale: bool = True
    auto_crop: bool = True
    enhance_contrast: bool = True
    spread_mode: SpreadMode = "split"
    webtoon_split: bool = True
    jpeg_quality: int = Field(default=80, ge=50, le=95)
    split_mode: SplitMode = "single_autofit"
    auto_fit_mb: float = Field(default=26.0, ge=10.0, le=180.0)
    max_volume_mb: float = Field(default=0.0, ge=0.0, le=200.0)
    pdf_dpi: int = Field(default=260, ge=150, le=400)
    auto_send: bool = False

    def resolved_profile(self) -> DeviceProfile:
        return DEVICE_PROFILES.get(self.device_profile, DEVICE_PROFILES["kpw3"])


class SmtpConfigPublic(BaseModel):
    provider: MailProvider = "qq"
    smtp_host: str = "smtp.qq.com"
    smtp_port: int = 465
    use_ssl: bool = True
    sender_email: str = ""
    kindle_email: str = ""
    has_auth_code: bool = False
    auth_code_hint: str = ""
    send_interval_sec: float = Field(default=6.0, ge=1.0, le=60.0)


class SmtpConfigUpdate(BaseModel):
    provider: MailProvider = "qq"
    smtp_host: str = "smtp.qq.com"
    smtp_port: int = Field(default=465, ge=1, le=65535)
    use_ssl: bool = True
    sender_email: str = ""
    kindle_email: str = ""
    auth_code: Optional[str] = None
    clear_auth_code: bool = False
    send_interval_sec: float = Field(default=6.0, ge=1.0, le=60.0)


class PageItem(BaseModel):
    index: int
    page_id: str
    source_name: str
    filename: str
    width: int
    height: int
    size_bytes: int
    included: bool = True
    note: str = ""


class VolumeArtifact(BaseModel):
    volume_index: int
    total_volumes: int
    title: str
    filename: str
    file_path: str
    size_bytes: int
    page_count: int
    send_status: VolumeSendStatus = "pending"
    send_error: str = ""
    sent_at: Optional[str] = None


class CleanReport(BaseModel):
    input_files: list[str] = Field(default_factory=list)
    detected_formats: dict[str, int] = Field(default_factory=dict)
    original_total_bytes: int = 0
    cleaned_total_bytes: int = 0
    output_total_bytes: int = 0
    extracted_raw_images: int = 0
    final_page_count: int = 0
    skipped_junk_files: list[str] = Field(default_factory=list)
    corrupted_files: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class JobState(BaseModel):
    """Serializable snapshot representation of the MangaJob aggregate root."""

    job_id: str
    book_title: str
    author: str = "KindleHelper"
    status: JobStatus = "queued"
    progress: int = 0
    stage_message: str = ""
    created_at: str
    updated_at: str
    options: ProcessOptions = Field(default_factory=ProcessOptions)
    report: CleanReport = Field(default_factory=CleanReport)
    pages: list[PageItem] = Field(default_factory=list)
    volumes: list[VolumeArtifact] = Field(default_factory=list)
    error: str = ""


@dataclass(frozen=True)
class ExtractedImage:
    """Domain value object representing an extracted and naturally sorted raw page."""

    file_path: Path
    logical_path: str
    origin_note: str = ""


class PreflightItem(BaseModel):
    id: str
    name: str
    status: CheckStatus
    summary: str
    detail: str = ""
    action_hint: str = ""
    action_url: str = ""


class PreflightReport(BaseModel):
    overall: CheckStatus
    is_frozen_exe: bool
    python_version: str
    os_info: str
    app_dir: str
    checked_at: str
    items: list[PreflightItem] = Field(default_factory=list)
