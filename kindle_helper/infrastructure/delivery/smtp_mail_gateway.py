from __future__ import annotations

import smtplib
import socket
import ssl
import time
from email import encoders
from email.mime.base import MIMEBase
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formatdate, make_msgid
from pathlib import Path
from typing import Callable, Optional

from ...domain.exceptions import MailDeliveryError
from ...domain.services.book_naming import make_ascii_attachment_name, sanitize_mail_subject
from ...domain.value_objects import SmtpConfigPublic


def validate_smtp_inputs(config: SmtpConfigPublic, auth_code: str, require_kindle: bool = True) -> None:
    if not config.smtp_host.strip():
        raise MailDeliveryError("请先填写 SMTP 服务器地址（QQ 邮箱为 smtp.qq.com）。")
    if not config.sender_email.strip() or "@" not in config.sender_email:
        raise MailDeliveryError("请先填写有效的发件邮箱地址（例如 123456@qq.com）。")
    if not auth_code.strip():
        raise MailDeliveryError("请先填写发件邮箱的 SMTP 授权码（注意：QQ 邮箱需使用 16 位授权码而非登录密码）。")
    if require_kindle:
        kindle = config.kindle_email.strip()
        if not kindle or "@" not in kindle:
            raise MailDeliveryError("请先填写 Kindle 收件邮箱地址（可在 KPW3 设置 → 您的账户 中查看）。")


def _friendly_smtp_error(exc: Exception, config: SmtpConfigPublic) -> MailDeliveryError:
    if isinstance(exc, MailDeliveryError):
        return exc
    if isinstance(exc, smtplib.SMTPAuthenticationError):
        return MailDeliveryError(
            "邮箱认证失败（535）：请检查是否开启了 POP3/SMTP 服务，"
            "并确认填入的是 16 位「SMTP 授权码」而不是 QQ/邮箱登录密码。"
        )
    if isinstance(exc, smtplib.SMTPDataError):
        code = getattr(exc, "smtp_code", 0)
        msg = str(exc)
        if code == 552 or "size" in msg.lower() or "limit" in msg.lower():
            return MailDeliveryError("邮件附件超出邮箱服务器体积限制，请在参数中调小「单卷体积上限」（建议 20~25 MB）后重新打包。")
        if code == 550 or "spam" in msg.lower() or "freq" in msg.lower():
            return MailDeliveryError(f"发件被邮箱服务器拒绝（{code}），可能触发发送频率限制，请稍候几分钟再试。详情：{msg}")
        return MailDeliveryError(f"SMTP 发送数据失败（{code}）：{msg}")
    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        return MailDeliveryError(f"收件地址 {config.kindle_email} 被拒绝，请核对 Kindle 邮箱拼写是否正确。")
    if isinstance(exc, (socket.timeout, TimeoutError)):
        return MailDeliveryError(f"连接 {config.smtp_host}:{config.smtp_port} 超时，请检查网络连接或防火墙设置。")
    if isinstance(exc, ssl.SSLError):
        return MailDeliveryError(f"SSL 握手失败（{config.smtp_host}:{config.smtp_port}）：请确认端口与 SSL 开关匹配（QQ 邮箱推荐使用 SSL 端口 465）。")
    return MailDeliveryError(f"邮件发送失败：{exc}")


def _open_smtp_connection(config: SmtpConfigPublic, auth_code: str, timeout: int = 45) -> smtplib.SMTP:
    ctx = ssl.create_default_context()
    if config.use_ssl:
        server: smtplib.SMTP = smtplib.SMTP_SSL(
            config.smtp_host,
            config.smtp_port,
            timeout=timeout,
            context=ctx,
        )
    else:
        server = smtplib.SMTP(config.smtp_host, config.smtp_port, timeout=timeout)
        server.ehlo()
        server.starttls(context=ctx)
        server.ehlo()
    server.login(config.sender_email.strip().lower(), auth_code.strip())
    return server


def test_smtp_connection(config: SmtpConfigPublic, auth_code: str) -> str:
    """Verify SMTP server login credentials without sending an email."""
    validate_smtp_inputs(config, auth_code, require_kindle=False)
    try:
        with _open_smtp_connection(config, auth_code, timeout=20) as server:
            server.noop()
        return f"SMTP 登录验证成功（{config.sender_email.strip().lower()} → {config.smtp_host}:{config.smtp_port}）"
    except Exception as exc:
        raise _friendly_smtp_error(exc, config) from exc


def build_epub_mime_message(
    sender_email: str,
    kindle_email: str,
    epub_path: Path,
    subject: str,
) -> MIMEMultipart:
    """Construct an Amazon Send-to-Kindle compliant MIME email with plain-ASCII attachment headers."""
    sender = sender_email.strip().lower()
    recipient = kindle_email.strip().lower()
    domain = sender.split("@", 1)[1] if "@" in sender else "localhost"
    ascii_filename = make_ascii_attachment_name(epub_path)
    subtype = "pdf" if ascii_filename.endswith(".pdf") else "epub+zip"

    msg = MIMEMultipart()
    msg["From"] = sender
    msg["To"] = recipient
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain=domain)
    msg["Subject"] = sanitize_mail_subject(subject)

    body = f"KindleHelper delivery.\nOriginal file: {epub_path.name}\nAttachment: {ascii_filename}\n"
    msg.attach(MIMEText(body, "plain", "utf-8"))

    data = epub_path.read_bytes()
    part = MIMEBase("application", subtype, name=ascii_filename)
    part.set_payload(data)
    encoders.encode_base64(part)
    part.add_header("Content-Disposition", "attachment", filename=ascii_filename)
    msg.attach(part)
    return msg


def send_epub_file(
    config: SmtpConfigPublic,
    auth_code: str,
    epub_path: Path,
    subject: Optional[str] = None,
    max_retries: int = 2,
    status_cb: Optional[Callable[[str], None]] = None,
) -> None:
    """Send a single EPUB/PDF file to the configured Kindle email via SMTP with retries."""
    validate_smtp_inputs(config, auth_code, require_kindle=True)
    if not epub_path.is_file():
        raise MailDeliveryError(f"找不到待发送的 EPUB 文件：{epub_path}")

    size_mb = epub_path.stat().st_size / (1024 * 1024)
    if size_mb > 28.5:
        raise MailDeliveryError(
            f"文件 {epub_path.name} 为 {size_mb:.1f} MB，经邮件 Base64 编码后约 {size_mb * 1.37:.1f} MB，"
            "可能超出亚马逊美东收件网关 40 MB 上限导致丢件。请使用「整本不分卷 · 智能压图（≤26 MB）」重新打包，"
            "或直接点右上角「网页传书 ↗」（支持 200 MB）拖入发送。"
        )

    msg_subject = subject or f"KindleHelper: {epub_path.stem}"
    msg = build_epub_mime_message(
        sender_email=config.sender_email,
        kindle_email=config.kindle_email,
        epub_path=epub_path,
        subject=msg_subject,
    )
    raw_bytes = msg.as_bytes()
    if len(raw_bytes) > int(39.5 * 1024 * 1024):
        raise MailDeliveryError(
            f"编码后的整封邮件体积为 {len(raw_bytes) / 1024 / 1024:.1f} MB，逼近亚马逊收件服务器 40 MB 硬上限。"
            "请调小单本压图上限或使用右上角「网页传书 ↗」发送。"
        )

    last_err: Optional[Exception] = None
    for attempt in range(max_retries + 1):
        try:
            if status_cb:
                retry_tag = f"（第 {attempt + 1} 次尝试）" if attempt > 0 else ""
                status_cb(f"正在通过 {config.smtp_host} 推送 {epub_path.name} ({size_mb:.1f} MB){retry_tag}...")
            with _open_smtp_connection(config, auth_code, timeout=120) as server:
                server.sendmail(
                    config.sender_email.strip().lower(),
                    [config.kindle_email.strip().lower()],
                    raw_bytes,
                )
            return
        except (smtplib.SMTPAuthenticationError, smtplib.SMTPRecipientsRefused, MailDeliveryError) as exc:
            raise _friendly_smtp_error(exc, config) from exc
        except smtplib.SMTPDataError as exc:
            if getattr(exc, "smtp_code", 0) == 552:
                raise _friendly_smtp_error(exc, config) from exc
            last_err = exc
        except Exception as exc:
            last_err = exc

        if attempt < max_retries:
            wait_sec = 3 * (attempt + 1)
            if status_cb:
                status_cb(f"发送遇网络波动，{wait_sec} 秒后自动重试...")
            time.sleep(wait_sec)

    raise _friendly_smtp_error(last_err or RuntimeError("未知发送错误"), config)


class SmtpMailGateway:
    """Concrete MailGateway adapter over Python smtplib."""

    def validate_config(self, config: SmtpConfigPublic, auth_code: str, require_kindle: bool = True) -> None:
        validate_smtp_inputs(config, auth_code, require_kindle=require_kindle)

    def test_connection(self, config: SmtpConfigPublic, auth_code: str) -> str:
        return test_smtp_connection(config, auth_code)

    def send_book(
        self,
        config: SmtpConfigPublic,
        auth_code: str,
        book_path: Path,
        subject: Optional[str] = None,
        max_retries: int = 2,
        status_cb: Optional[Callable[[str], None]] = None,
    ) -> None:
        send_epub_file(
            config=config,
            auth_code=auth_code,
            epub_path=book_path,
            subject=subject,
            max_retries=max_retries,
            status_cb=status_cb,
        )
