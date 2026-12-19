from __future__ import annotations

from pathlib import Path
from typing import Callable, Optional, Protocol

from ..value_objects import SmtpConfigPublic


class MailGateway(Protocol):
    def validate_config(self, config: SmtpConfigPublic, auth_code: str, require_kindle: bool = True) -> None: ...

    def test_connection(self, config: SmtpConfigPublic, auth_code: str) -> str: ...

    def send_book(
        self,
        config: SmtpConfigPublic,
        auth_code: str,
        book_path: Path,
        subject: Optional[str] = None,
        max_retries: int = 2,
        status_cb: Optional[Callable[[str], None]] = None,
    ) -> None: ...
