from __future__ import annotations

import json
import re
from abc import ABC, abstractmethod

from .metrics import RowMetricsTracker, extract_usage_fields
from .models import SearchHit
from .page_fetcher import canonicalize_url
from .utils import compact_domain


class SearchClient(ABC):
    @abstractmethod
    def search(
        self,
        query: str,
        max_results: int,
        metrics_tracker: RowMetricsTracker | None = None,
    ) -> list[SearchHit]:
        raise NotImplementedError


class OpenAIWebSearchClient(SearchClient):
    """Search client backed by the OpenAI Responses API web search tool."""

    def __init__(self, *, model: str) -> None:
        self.model = model

    def search(
        self,
        query: str,
        max_results: int,
        metrics_tracker: RowMetricsTracker | None = None,
    ) -> list[SearchHit]:
        try:
            from openai import OpenAI
        except ImportError as exc:
            raise RuntimeError("The openai package is required for OpenAI web search.") from exc

        client = OpenAI()
        try:
            response = client.responses.create(
                model=self.model,
                tools=[{"type": "web_search"}],
                tool_choice="auto",
                text={
                    "format": {
                        "type": "json_schema",
                        "name": "lp_search_hits",
                        "schema": {
                            "type": "object",
                            "additionalProperties": False,
                            "properties": {
                                "results": {
                                    "type": "array",
                                    "items": {
                                        "type": "object",
                                        "additionalProperties": False,
                                        "properties": {
                                            "title": {"type": "string"},
                                            "url": {"type": "string"},
                                            "snippet": {"type": "string"},
                                            "source_label": {
                                                "type": "string",
                                                "enum": ["LinkedIn", "News", "Web"],
                                            },
                                            "published_at": {"type": "string"},
                                        },
                                        "required": ["title", "url", "snippet", "source_label", "published_at"],
                                    },
                                }
                            },
                            "required": ["results"],
                        },
                        "strict": True,
                    }
                },
                input=(
                    f"Use web search to find up to {max_results} public results for this query: {query}\n"
                    "Return only the most relevant public results as JSON.\n"
                    "Prefer official LinkedIn company pages, official press releases, and reputable news.\n"
                    "Use source_label values LinkedIn, News, or Web only.\n"
                    "If published date is unknown, use an empty string."
                ),
            )
        except Exception:
            return []
        if metrics_tracker is not None:
            usage = extract_usage_fields(response)
            metrics_tracker.record_model_usage(model=self.model, call_kind="web_search", **usage)

        output_text = getattr(response, "output_text", "") or ""
        if not output_text:
            return []

        try:
            payload = json.loads(output_text)
        except json.JSONDecodeError:
            return []

        hits: list[SearchHit] = []
        for item in payload.get("results", [])[:max_results]:
            url = canonicalize_url(str(item.get("url", "")))
            if not url:
                continue
            hits.append(
                SearchHit(
                    title=str(item.get("title", "")),
                    url=url,
                    snippet=str(item.get("snippet", "")),
                    source_label=str(item.get("source_label", "Web")),
                    published_at=str(item.get("published_at", "")),
                    domain=compact_domain(url),
                )
            )
        return hits


def build_search_client(*, model: str) -> SearchClient:
    return OpenAIWebSearchClient(model=model)


def build_search_queries(entity_name: str) -> list[str]:
    return [
        f'"{entity_name}" LinkedIn',
        f'"{entity_name}" press release',
        f'"{entity_name}" impact investing',
        f'"{entity_name}" climate investing',
    ]


LOW_VALUE_PATH_TOKENS = (
    "sitemap",
    "/tag/",
    "/tags",
    "/search",
    "/category/",
    "/archive",
    "/feed",
)

LOW_VALUE_DOMAIN_TOKENS = (
    "buzzfile",
    "ent.news",
    "zoominfo",
    "theorg",
    "rocketreach",
    "signalhire",
    "yahoo.com",
)


def is_low_value_source_url(url: str, title: str, snippet: str) -> bool:
    lowered_url = (url or "").lower()
    lowered_title = (title or "").lower()
    lowered_snippet = (snippet or "").lower()
    if any(token in compact_domain(url) for token in LOW_VALUE_DOMAIN_TOKENS):
        return True
    if any(token in lowered_url for token in ("/in/", "/posts/", "/feed/", "/jobs/")):
        return True
    if lowered_url.endswith(".pdf"):
        return True
    if any(token in lowered_url for token in LOW_VALUE_PATH_TOKENS):
        return True
    if "sitemap" in lowered_title or "sitemap" in lowered_snippet:
        return True
    if "company profile" in lowered_title and len(re.sub(r"\W+", "", lowered_snippet)) < 120:
        return True
    return False


def collect_supporting_search_hits(
    client: SearchClient,
    entity_name: str,
    canonical_website: str,
    max_results: int,
    metrics_tracker: RowMetricsTracker | None = None,
) -> list[SearchHit]:
    official_domain = compact_domain(canonical_website)
    queries = build_search_queries(entity_name)
    hits: list[SearchHit] = []
    for query in queries:
        if len(hits) >= max_results:
            break
        hits.extend(client.search(query, max_results=max_results, metrics_tracker=metrics_tracker))

    deduped: list[SearchHit] = []
    seen: set[str] = set()
    for hit in hits:
        normalized_url = canonicalize_url(hit.url)
        domain = compact_domain(normalized_url)
        if not normalized_url or normalized_url in seen:
            continue
        if official_domain and domain == official_domain:
            continue
        seen.add(normalized_url)
        hit.url = normalized_url
        hit.domain = domain
        deduped.append(hit)
        if len(deduped) >= max_results:
            break
    return deduped
