from __future__ import annotations

from typing import Protocol

from ..value_objects import ProcessOptions, SmtpConfigPublic, SmtpConfigUpdate


class ConfigRepository(Protocol):
    def get_smtp_secret(self) -> tuple[SmtpConfigPublic, str]: ...

    def get_smtp_public(self) -> SmtpConfigPublic: ...

    def update_smtp(self, update: SmtpConfigUpdate) -> SmtpConfigPublic: ...

    def get_default_options(self) -> ProcessOptions: ...

    def update_default_options(self, options: ProcessOptions) -> ProcessOptions: ...
