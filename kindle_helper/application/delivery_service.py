from __future__ import annotations

import shutil
import tempfile
from pathlib import Path

from ..domain.ports.book_packager import BookPackager
from ..domain.ports.config_repository import ConfigRepository
from ..domain.ports.mail_gateway import MailGateway
from ..domain.value_objects import ProcessOptions, SmtpConfigPublic, SmtpConfigUpdate


class DeliveryApplicationService:
    """Application Service for SMTP settings, connection verification, and connectivity test books."""

    def __init__(
        self,
        config_repo: ConfigRepository,
        packager: BookPackager,
        mail_gateway: MailGateway,
    ) -> None:
        self._config_repo = config_repo
        self._packager = packager
        self._mail_gateway = mail_gateway

    def get_smtp_config(self) -> SmtpConfigPublic:
        return self._config_repo.get_smtp_public()

    def update_smtp_config(self, payload: SmtpConfigUpdate) -> SmtpConfigPublic:
        return self._config_repo.update_smtp(payload)

    def get_default_options(self) -> ProcessOptions:
        return self._config_repo.get_default_options()

    def update_default_options(self, options: ProcessOptions) -> ProcessOptions:
        return self._config_repo.update_default_options(options)

    def test_smtp_login(self) -> str:
        cfg, auth_code = self._config_repo.get_smtp_secret()
        return self._mail_gateway.test_connection(cfg, auth_code)

    def send_connectivity_test_book(self) -> str:
        cfg, auth_code = self._config_repo.get_smtp_secret()
        opts = self._config_repo.get_default_options()
        profile = opts.resolved_profile()
        tmp_dir = Path(tempfile.mkdtemp(prefix="kh_test_"))
        try:
            epub_path = tmp_dir / "KindleHelper_Test.epub"
            self._packager.build_connectivity_test_book(epub_path, profile=profile)
            self._mail_gateway.send_book(
                config=cfg,
                auth_code=auth_code,
                book_path=epub_path,
                subject="KindleHelper Connectivity Test",
                max_retries=1,
            )
            return (
                f"测试书（KindleHelper_Test.epub）已由 {cfg.sender_email.lower()} 发往 {cfg.kindle_email.lower()}。"
                "请检查 QQ 邮箱是否收到亚马逊验证/回执邮件，并在 KPW3 上点「同步您的 Kindle」。"
            )
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)
