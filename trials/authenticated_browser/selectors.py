from __future__ import annotations

import re
from typing import Any


def normalize_text(value: str) -> str:
    return " ".join(value.replace("\xa0", " ").split())


def first_text(page: Any, selectors: list[str], timeout_ms: int = 1500) -> str | None:
    for selector in selectors:
        try:
            locator = page.locator(selector).first
            locator.wait_for(state="visible", timeout=timeout_ms)
            text = normalize_text(locator.inner_text(timeout=timeout_ms))
            if text:
                return text
        except Exception:
            continue
    return None


def extract_url_slug(url: str, pattern: str) -> str | None:
    match = re.search(pattern, url, flags=re.IGNORECASE)
    if not match:
        return None
    value = match.group(1).strip()
    return value or None


def extract_title_prefix(page: Any, delimiter: str = " - ") -> str | None:
    title = extract_title_tag(page)
    if not title:
        return None
    if delimiter and delimiter in title:
        prefix = normalize_text(title.split(delimiter, 1)[0])
        return prefix or None
    return title


def extract_title_tag(page: Any) -> str | None:
    try:
        html = page.content()
        match = re.search(r"<title>(.*?)</title>", html, flags=re.IGNORECASE | re.DOTALL)
        if match:
            text = normalize_text(match.group(1))
            if text:
                return text
    except Exception:
        pass
    try:
        locator = page.locator("title").first
        text = normalize_text(locator.inner_text(timeout=1500))
        if text:
            return text
    except Exception:
        pass
    try:
        title = normalize_text(page.title())
        return title or None
    except Exception:
        return None


def extract_regex_value(text: str, pattern: str, group: int = 1) -> str | None:
    match = re.search(pattern, text, flags=re.IGNORECASE)
    if not match:
        return None
    try:
        value = normalize_text(match.group(group))
    except IndexError:
        return None
    return value or None


def slug_to_title_case(value: str) -> str | None:
    cleaned = normalize_text(value.replace("-", " ").replace("_", " "))
    if not cleaned:
        return None
    return " ".join(part.capitalize() for part in cleaned.split())


def extract_field(page: Any, field: dict[str, Any]) -> str | None:
    kind = field.get("kind", "text")
    if kind == "text":
        return first_text(page, list(field.get("selectors", [])))
    if kind == "title_prefix":
        delimiter = str(field.get("delimiter", " - "))
        return extract_title_prefix(page, delimiter=delimiter)
    if kind == "regex_from_title":
        title = extract_title_tag(page)
        if not title:
            return None
        pattern = str(field.get("pattern", "")).strip()
        if not pattern:
            return None
        group = int(field.get("group", 1))
        return extract_regex_value(title, pattern, group=group)
    if kind == "regex_from_text":
        source_text = first_text(page, list(field.get("selectors", [])))
        if not source_text:
            return None
        pattern = str(field.get("pattern", "")).strip()
        if not pattern:
            return None
        group = int(field.get("group", 1))
        return extract_regex_value(source_text, pattern, group=group)
    if kind == "url_slug":
        pattern = str(field.get("pattern", "")).strip()
        if not pattern:
            return None
        return extract_url_slug(page.url, pattern)
    if kind == "url_slug_title_case":
        pattern = str(field.get("pattern", "")).strip()
        if not pattern:
            return None
        value = extract_url_slug(page.url, pattern)
        if not value:
            return None
        return slug_to_title_case(value)
    raise ValueError(f"Unsupported field kind: {kind}")
