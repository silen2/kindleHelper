from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from ...domain.value_objects import (
    ProcessOptions,
    SMTP_PRESETS,
    SmtpConfigPublic,
    SmtpConfigUpdate,
)
from ..paths import CONFIG_PATH
from .dpapi_cipher import dpapi_protect, dpapi_unprotect, mask_secret


class JsonConfigRepository:
    """JSON + Windows DPAPI implementation of ConfigRepository."""

    def __init__(self, config_path: Path | None = None) -> None:
        self.config_path = config_path or CONFIG_PATH
        self.config_path.parent.mkdir(parents=True, exist_ok=True)

    def _load_raw(self) -> dict[str, Any]:
        if not self.config_path.exists():
            return {
                "smtp": {
                    "provider": "qq",
                    "smtp_host": "smtp.qq.com",
                    "smtp_port": 465,
                    "use_ssl": True,
                    "sender_email": "",
                    "kindle_email": "",
                    "auth_code_enc": "",
                    "send_interval_sec": 6.0,
                },
                "default_options": ProcessOptions().model_dump(),
            }
        try:
            return json.loads(self.config_path.read_text(encoding="utf-8"))
        except Exception:
            return {}

    def _save_raw(self, data: dict[str, Any]) -> None:
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.config_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, self.config_path)

    def get_smtp_secret(self) -> tuple[SmtpConfigPublic, str]:
        raw = self._load_raw()
        smtp = raw.get("smtp", {})
        auth_code = dpapi_unprotect(smtp.get("auth_code_enc", ""))
        public = SmtpConfigPublic(
            provider=smtp.get("provider", "qq"),
            smtp_host=smtp.get("smtp_host", "smtp.qq.com"),
            smtp_port=int(smtp.get("smtp_port", 465)),
            use_ssl=bool(smtp.get("use_ssl", True)),
            sender_email=smtp.get("sender_email", ""),
            kindle_email=smtp.get("kindle_email", ""),
            has_auth_code=bool(auth_code),
            auth_code_hint=mask_secret(auth_code),
            send_interval_sec=float(smtp.get("send_interval_sec", 6.0)),
        )
        return public, auth_code

    def get_smtp_public(self) -> SmtpConfigPublic:
        public, _ = self.get_smtp_secret()
        return public

    def update_smtp(self, update: SmtpConfigUpdate) -> SmtpConfigPublic:
        raw = self._load_raw()
        smtp = raw.get("smtp", {})
        existing_enc = smtp.get("auth_code_enc", "")

        if update.clear_auth_code:
            new_enc = ""
        elif update.auth_code is not None and update.auth_code.strip() != "":
            new_enc = dpapi_protect(update.auth_code.strip())
        else:
            new_enc = existing_enc

        host = update.smtp_host.strip()
        port = update.smtp_port
        use_ssl = update.use_ssl
        if update.provider != "custom" and not host:
            preset = SMTP_PRESETS[update.provider]
            host = str(preset["smtp_host"])
            port = int(preset["smtp_port"])
            use_ssl = bool(preset["use_ssl"])

        raw["smtp"] = {
            "provider": update.provider,
            "smtp_host": host,
            "smtp_port": port,
            "use_ssl": use_ssl,
            "sender_email": update.sender_email.strip().lower(),
            "kindle_email": update.kindle_email.strip().lower(),
            "auth_code_enc": new_enc,
            "send_interval_sec": update.send_interval_sec,
        }
        self._save_raw(raw)
        return self.get_smtp_public()

    def get_default_options(self) -> ProcessOptions:
        raw = self._load_raw()
        opts = raw.get("default_options")
        if not isinstance(opts, dict):
            return ProcessOptions()
        try:
            return ProcessOptions(**opts)
        except Exception:
            return ProcessOptions()

    def update_default_options(self, options: ProcessOptions) -> ProcessOptions:
        raw = self._load_raw()
        raw["default_options"] = options.model_dump()
        self._save_raw(raw)
        return options
