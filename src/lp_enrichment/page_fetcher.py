from __future__ import annotations

import re
from html import unescape
from html.parser import HTMLParser
from typing import Iterable
from urllib.parse import urljoin, urlparse, urlunparse

from .models import FetchedPage
from .utils import compact_domain


class _PageParser(HTMLParser):
    def __init__(self, base_url: str) -> None:
        super().__init__()
        self.base_url = base_url
        self.in_title = False
        self.skip_depth = 0
        self.title_parts: list[str] = []
        self.text_parts: list[str] = []
        self.links: list[str] = []
        self.meta_published_at = ""

    def handle_starttag(self, tag: str, attrs: Iterable[tuple[str, str | None]]) -> None:
        lowered = tag.lower()
        attr_map = {key.lower(): value for key, value in attrs if key}
        if lowered == "title":
            self.in_title = True
        if lowered in {"script", "style", "noscript"}:
            self.skip_depth += 1
        if lowered == "a":
            href = attr_map.get("href")
            if href:
                self.links.append(urljoin(self.base_url, href))
        if lowered == "meta":
            prop = (attr_map.get("property") or attr_map.get("name") or "").lower()
            if prop in {
                "article:published_time",
                "og:article:published_time",
                "pubdate",
                "publishdate",
                "timestamp",
                "date",
                "dc.date",
            }:
                self.meta_published_at = attr_map.get("content") or self.meta_published_at

    def handle_endtag(self, tag: str) -> None:
        lowered = tag.lower()
        if lowered == "title":
            self.in_title = False
        if lowered in {"script", "style", "noscript"} and self.skip_depth:
            self.skip_depth -= 1

    def handle_data(self, data: str) -> None:
        if self.skip_depth:
            return
        cleaned = " ".join(data.split())
        if not cleaned:
            return
        if self.in_title:
            self.title_parts.append(cleaned)
        else:
            self.text_parts.append(cleaned)


def fetch_page(session, url: str, timeout_seconds: int) -> FetchedPage | None:
    normalized_url = canonicalize_url(url)
    if not normalized_url:
        return None
    try:
        response = session.get(normalized_url, timeout=timeout_seconds, allow_redirects=True)
    except Exception:
        return None
    if response.status_code >= 400:
        return None
    content_type = response.headers.get("Content-Type", "").lower()
    if "html" not in content_type:
        return None
    parser = _PageParser(response.url)
    parser.feed(response.text)
    title = " ".join(parser.title_parts).strip()
    text = unescape(" ".join(parser.text_parts))
    text = re.sub(r"\s+", " ", text).strip()
    extraction_quality, extraction_flags = assess_extraction_quality(title, text)
    return FetchedPage(
        url=normalized_url,
        final_url=canonicalize_url(response.url),
        title=title,
        text=text,
        domain=compact_domain(response.url),
        links=dedupe_urls(parser.links),
        published_at=parser.meta_published_at,
        extraction_quality=extraction_quality,
        extraction_flags=extraction_flags,
    )


def summarize_text(text: str, *, max_length: int = 500) -> str:
    if not text:
        return ""
    sentences = re.split(r"(?<=[.!?])\s+", text)
    selected: list[str] = []
    current_length = 0
    for sentence in sentences:
        cleaned = sentence.strip()
        if len(cleaned) < 40:
            continue
        selected.append(cleaned)
        current_length += len(cleaned) + 1
        if current_length >= max_length:
            break
    snippet = " ".join(selected)
    if len(snippet) > max_length:
        snippet = snippet[: max_length - 3].rstrip() + "..."
    return snippet


def dedupe_urls(urls: Iterable[str]) -> list[str]:
    seen: set[str] = set()
    deduped: list[str] = []
    for url in urls:
        dedupe_key = url_dedupe_key(url)
        normalized = canonicalize_url(url)
        if not normalized or not dedupe_key or dedupe_key in seen:
            continue
        seen.add(dedupe_key)
        deduped.append(normalized)
    return deduped


def canonicalize_url(url: str) -> str:
    cleaned = (url or "").strip()
    if not cleaned or cleaned.startswith(("mailto:", "tel:", "#", "javascript:")):
        return ""
    parsed = urlparse(cleaned if re.match(r"^[a-z]+://", cleaned, re.I) else f"https://{cleaned}")
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        return ""
    netloc = parsed.netloc.lower()
    if netloc.endswith(":80") and parsed.scheme.lower() == "http":
        netloc = netloc[:-3]
    if netloc.endswith(":443") and parsed.scheme.lower() == "https":
        netloc = netloc[:-4]
    path = re.sub(r"/{2,}", "/", parsed.path or "/").rstrip("/")
    normalized = parsed._replace(
        scheme=parsed.scheme.lower(),
        netloc=netloc,
        path=path,
        params="",
        query="",
        fragment="",
    )
    return urlunparse(normalized).rstrip("/")


def url_dedupe_key(url: str) -> str:
    normalized = canonicalize_url(url)
    if not normalized:
        return ""
    parsed = urlparse(normalized)
    path = (parsed.path or "/").rstrip("/") or "/"
    return f"{compact_domain(normalized)}{path.lower()}"


def assess_extraction_quality(title: str, text: str) -> tuple[str, list[str]]:
    flags: list[str] = []
    combined = f"{title} {text}".strip()
    if not combined:
        return "low", ["empty_extraction"]
    if len(text) < 120:
        flags.append("too_short")
    mojibake_markers = ("â€™", "â€œ", "â€", "Ã", "ï", "\ufffd")
    if any(marker in combined for marker in mojibake_markers):
        flags.append("garbled_encoding")
    alpha_chars = sum(1 for char in combined if char.isalpha())
    asciiish_words = re.findall(r"[A-Za-z]{3,}", combined)
    if alpha_chars < max(40, len(combined) * 0.2):
        flags.append("low_semantic_text")
    if len(asciiish_words) < 20 and len(combined) > 200:
        flags.append("weak_readability")
    if flags:
        if "garbled_encoding" in flags or "low_semantic_text" in flags:
            return "low", flags
        return "review", flags
    return "normal", []
