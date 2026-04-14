from __future__ import annotations

from urllib.parse import urlparse

from .models import FetchedPage, MasterRow, SearchHit
from .page_fetcher import dedupe_urls
from .utils import compact_domain, normalize_website


EXCLUDED_DISCOVERY_DOMAINS = (
    "linkedin.com",
    "crunchbase.com",
    "pitchbook.com",
    "facebook.com",
    "x.com",
    "twitter.com",
    "instagram.com",
    "wikipedia.org",
)

RELEVANT_PATH_TOKENS = (
    "about",
    "team",
    "service",
    "solution",
    "impact",
    "sustain",
    "portfolio",
    "invest",
    "press",
    "news",
    "insight",
)

IRRELEVANT_PATH_TOKENS = (
    "privacy",
    "legal",
    "terms",
    "cookie",
    "careers",
    "job",
    "sitemap",
    "tag",
    "archive",
    "feed",
)


def resolve_canonical_website(row: MasterRow, search_hits: list[SearchHit] | None = None) -> tuple[str, str, list[str]]:
    website = normalize_website(row.website)
    if website:
        return website, "input", []
    if search_hits:
        for hit in search_hits:
            domain = compact_domain(hit.url)
            if not domain or any(token in domain for token in EXCLUDED_DISCOVERY_DOMAINS):
                continue
            return f"https://{domain}", "search", ["Canonical website inferred from search results."]
    return "", "unresolved", ["No canonical website was provided or confidently discovered."]


def discover_internal_urls(page: FetchedPage, canonical_website: str, max_pages: int) -> list[str]:
    canonical_domain = compact_domain(canonical_website)
    candidates: list[tuple[int, str]] = []
    for url in page.links:
        parsed = urlparse(url)
        if compact_domain(url) != canonical_domain:
            continue
        lowered = parsed.path.lower()
        if any(token in lowered for token in IRRELEVANT_PATH_TOKENS):
            continue
        score = 0
        if any(token in lowered for token in RELEVANT_PATH_TOKENS):
            score += 5
        if lowered.count("/") <= 2:
            score += 1
        candidates.append((score, url))
    ordered = [url for _, url in sorted(candidates, key=lambda item: item[0], reverse=True)]
    discovered = [canonical_website] + ordered
    return dedupe_urls(discovered)[:max_pages]
