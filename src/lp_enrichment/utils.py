from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import urlparse


def slugify(value: str) -> str:
    normalized = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return normalized or "entity"


def normalize_website(value: str) -> str:
    website = (value or "").strip()
    if not website:
        return ""
    if website.startswith("http://") or website.startswith("https://"):
        return website
    return f"https://{website}"


def compact_domain(url: str) -> str:
    if not url:
        return ""
    parsed = urlparse(url)
    netloc = parsed.netloc.lower()
    if netloc.startswith("www."):
        netloc = netloc[4:]
    return netloc


def ensure_parent(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
