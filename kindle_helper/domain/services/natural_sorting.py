from __future__ import annotations

import re
from pathlib import PurePosixPath
from typing import Any

# Chinese numeral mapping for natural sorting of manga volumes / chapters / pages
_CN_DIGITS = {
    "零": 0,
    "〇": 0,
    "一": 1,
    "二": 2,
    "两": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
}
_CN_UNITS = {
    "十": 10,
    "百": 100,
    "千": 1000,
    "万": 10000,
}

_CN_NUM_PATTERN = re.compile(
    r"(第)([零〇一二两三四五六七八九十百千万]+)([卷册话回章集部篇页回]?)"
)
_STANDALONE_CN_CHAPTER = re.compile(
    r"^([零〇一二两三四五六七八九十百千万]+)([卷册话回章集部篇页])$"
)
_TOKEN_PATTERN = re.compile(r"(\d+)")

_COVER_RE = re.compile(r"^(cover|front[\s_-]?cover|封面|表紙|000?[\s_-]?cover)([\s_-]?\d*)?$", re.IGNORECASE)
_BACK_COVER_RE = re.compile(r"^(back[\s_-]?cover|封底|裏表紙|end|后记|後記|credits?)([\s_-]?\d*)?$", re.IGNORECASE)
_PROLOGUE_RE = re.compile(r"^(序章|序幕|楔子|前言|prologue|intro)", re.IGNORECASE)
_EXTRA_RE = re.compile(r"^(番外|特典|附录|附錄|特别篇|extra|omake|bonus)", re.IGNORECASE)


def chinese_to_int(text: str) -> int:
    """Convert standard Chinese numerals (up to 99999) into an integer."""
    if not text:
        return 0
    if all(ch in _CN_DIGITS for ch in text):
        val = 0
        for ch in text:
            val = val * 10 + _CN_DIGITS[ch]
        return val

    total = 0
    section = 0
    number = 0
    for ch in text:
        if ch in _CN_DIGITS:
            number = _CN_DIGITS[ch]
        elif ch in _CN_UNITS:
            unit = _CN_UNITS[ch]
            if unit == 10000:
                section = (section + number) * unit
                total += section
                section = 0
                number = 0
            else:
                if number == 0 and unit == 10 and section == 0:
                    number = 1
                section += number * unit
                number = 0
    return total + section + number


def _normalize_chinese_numerals(segment: str) -> str:
    def _replace_di(match: re.Match[str]) -> str:
        prefix, cn_num, suffix = match.groups()
        return f"{prefix}{chinese_to_int(cn_num)}{suffix}"

    result = _CN_NUM_PATTERN.sub(_replace_di, segment)
    m = _STANDALONE_CN_CHAPTER.match(result)
    if m:
        cn_num, suffix = m.groups()
        result = f"{chinese_to_int(cn_num)}{suffix}"
    return result


def _segment_priority(segment: str, is_leaf: bool) -> int:
    stem = PurePosixPath(segment).stem.strip() if is_leaf else segment.strip()
    if _COVER_RE.match(stem):
        return 0
    if _PROLOGUE_RE.match(stem):
        return 1
    if _EXTRA_RE.match(stem):
        return 3
    if _BACK_COVER_RE.match(stem):
        return 4
    return 2


def _tokenize_natural(text: str) -> tuple[tuple[int, Any], ...]:
    normalized = _normalize_chinese_numerals(text.lower())
    parts = _TOKEN_PATTERN.split(normalized)
    tokens: list[tuple[int, Any]] = []
    for part in parts:
        if not part:
            continue
        if part.isdigit():
            tokens.append((0, int(part)))
            tokens.append((0, len(part)))
        else:
            tokens.append((1, part))
    return tuple(tokens)


def natural_sort_key(path_str: str) -> tuple[Any, ...]:
    """Generate a crash-proof natural sort key for nested manga paths.

    Handles:
    - Folder-by-folder hierarchy ordering
    - Arabic numerals: 1 < 2 < 10
    - Chinese numerals: 第一话 < 第二话 < 第十话 < 第二十三卷
    - Cover priority (cover/封面 first) and back-cover/extra priority (封底/番外 last)
    """
    cleaned = path_str.replace("\\", "/").strip("/")
    segments = [seg for seg in cleaned.split("/") if seg]
    if not segments:
        return ()

    key_parts: list[Any] = []
    last_idx = len(segments) - 1
    for idx, seg in enumerate(segments):
        is_leaf = idx == last_idx
        prio = _segment_priority(seg, is_leaf=is_leaf)
        if is_leaf:
            p = PurePosixPath(seg)
            stem_tokens = _tokenize_natural(p.stem)
            ext_tokens = _tokenize_natural(p.suffix)
            key_parts.append((prio, 0, stem_tokens, ext_tokens))
        else:
            key_parts.append((prio, 1, _tokenize_natural(seg), ()))
    return tuple(key_parts)
