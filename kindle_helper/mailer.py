"""Backward-compatible facade re-exporting Infrastructure SMTP mail gateway adapter."""
from .domain.exceptions import MailDeliveryError as MailerError
from .domain.services.book_naming import make_ascii_attachment_name, sanitize_mail_subject
from .infrastructure.delivery.smtp_mail_gateway import (
    SmtpMailGateway,
    build_epub_mime_message,
    send_epub_file,
    test_smtp_connection,
    validate_smtp_inputs as _validate_smtp_inputs,
)

__all__ = [
    "MailerError",
    "SmtpMailGateway",
    "_validate_smtp_inputs",
    "build_epub_mime_message",
    "make_ascii_attachment_name",
    "sanitize_mail_subject",
    "send_epub_file",
    "test_smtp_connection",
]
