from __future__ import annotations

import hashlib
import html
import re
from pathlib import Path

_ILLEGAL_XML_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_ARCHIVE_SUFFIXES = (".tar.gz", ".tgz", ".zip", ".cbz", ".rar", ".cbr", ".7z", ".cb7", ".pdf", ".tar")


def xml_text(value: str, fallback: str = "KindleHelper") -> str:
    """Strip XML 1.0 illegal control characters, ensure non-empty value, and XML-escape."""
    cleaned = _ILLEGAL_XML_RE.sub("", value or "").strip()
    return html.escape(cleaned or fallback)


def sanitize_filename(name: str, fallback: str = "manga") -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .")
    if not cleaned:
        cleaned = fallback
    return cleaned[:90]


def infer_book_title(paths: list[Path]) -> str:
    """Infer a clean display title from one or more input file/folder paths."""
    if not paths:
        return "未命名漫画"
    first = paths[0]
    name = first.name
    low = name.lower()
    stripped = False
    for ext in _ARCHIVE_SUFFIXES:
        if low.endswith(ext):
            name = name[: -len(ext)]
            stripped = True
            break
    if not stripped and first.suffix and not first.is_dir():
        name = first.stem
    name = name.strip() or "未命名漫画"
    if len(paths) > 1:
        return f"{name} 等{len(paths)}项"
    return name


def make_ascii_attachment_name(file_path: Path) -> str:
    """Return a strictly plain-ASCII filename (.epub or .pdf) for Amazon Send-to-Kindle compatibility.

    Amazon's legacy mail parser frequently drops or rejects RFC 2231 `filename*=utf-8''...` headers.
    Kindle reads the real Chinese title from `<dc:title>` inside the EPUB, so keeping the email
    attachment filename pure ASCII guarantees reliable delivery while preserving Chinese titles on Kindle.
    """
    ext = file_path.suffix.lower() if file_path.suffix.lower() in (".epub", ".pdf") else ".epub"
    stem = file_path.stem
    vol_match = re.search(r"第(\d+)卷_共(\d+)卷", stem)
    vol_suffix = f"_vol{vol_match.group(1)}_of_{vol_match.group(2)}" if vol_match else ""
    base_stem = re.sub(r"_?第\d+卷_共\d+卷", "", stem)
    ascii_letters = re.findall(r"[A-Za-z]", base_stem)
    if len(ascii_letters) >= 3:
        ascii_stem = re.sub(r"[^A-Za-z0-9-]+", "_", base_stem).strip("_")[:48]
    else:
        digest = hashlib.md5(stem.encode("utf-8")).hexdigest()[:6]
        ascii_stem = f"KindleHelper_Manga_{digest}"
    if vol_suffix and vol_suffix not in ascii_stem:
        ascii_stem = f"{ascii_stem}{vol_suffix}"
    return f"{ascii_stem}{ext}"


def sanitize_mail_subject(subject: str) -> str:
    """Return a clean printable-ASCII mail subject avoiding dangling colons or accidental 'convert' triggers."""
    cleaned = re.sub(r"[^\x20-\x7E]+", " ", subject or "")
    cleaned = re.sub(r"\bconvert\b", "book", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" :-_")
    if not cleaned or cleaned.lower() == "kindlehelper":
        return "KindleHelper Book Delivery"
    return cleaned[:78]
