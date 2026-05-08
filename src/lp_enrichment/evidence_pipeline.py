from __future__ import annotations

from typing import TYPE_CHECKING

from .agentic_evidence import AgenticEvidenceCollector, _add_considered, _add_rejected, _empty_trace
from .evidence_extraction import evidence_from_page, evidence_from_search_hit
from .evidence_store import evidence_path_for_row, load_evidence_bundle, save_evidence_bundle
from .models import AppConfig, EvidenceBundle, EvidenceRecord, MasterRow
from .page_fetcher import canonicalize_url, fetch_page, url_dedupe_key
from .utils import compact_domain
from .website_discovery import discover_internal_urls, resolve_canonical_website
from .web_search import build_search_client, build_search_queries, is_low_value_source_url

if TYPE_CHECKING:
    from .metrics import RowMetricsTracker


class EvidenceCollector:
    """Compatibility wrapper that dispatches to the configured evidence mode."""

    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self.scripted_collector = ScriptedEvidenceCollector(config)
        self.agentic_collector = AgenticEvidenceCollector(config)
        self.collector = self.agentic_collector if config.evidence_mode == "agentic" else self.scripted_collector

    def collect(self, row: MasterRow, metrics_tracker: RowMetricsTracker | None = None) -> EvidenceBundle:
        return self.collector.collect(row, metrics_tracker=metrics_tracker)

    def collect_agentic(
        self,
        row: MasterRow,
        metrics_tracker: RowMetricsTracker | None = None,
        *,
        ignore_cache: bool = False,
    ) -> EvidenceBundle:
        return self.agentic_collector.collect(row, metrics_tracker=metrics_tracker, ignore_cache=ignore_cache)


class ScriptedEvidenceCollector:
    """Current bounded scripted collector with full observability trace."""

    def __init__(self, config: AppConfig) -> None:
        self.config = config
        try:
            import requests
        except ImportError as exc:
            raise RuntimeError("The requests package is required for evidence collection.") from exc
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": config.user_agent})
        self.search_client = build_search_client(model=config.search_model)

    def collect(self, row: MasterRow, metrics_tracker: RowMetricsTracker | None = None) -> EvidenceBundle:
        evidence_path = evidence_path_for_row(self.config.evidence_dir, row)
        if evidence_path.exists() and not self.config.refresh_evidence:
            bundle = load_evidence_bundle(evidence_path)
            bundle.trace.setdefault("mode", "scripted")
            bundle.trace.setdefault("stopping_reason", "cache_hit")
            return bundle

        evidence: list[EvidenceRecord] = []
        warnings: list[str] = []
        trace = _empty_trace(mode="scripted")
        seen_urls: set[str] = set()
        failed_urls: set[str] = set()

        initial_hits = []
        if not row.website:
            for query in build_search_queries(row.entity_name):
                if len(initial_hits) >= min(3, self.config.max_search_results):
                    break
                trace["queries_used"].append(query)
                trace["search_rounds"] += 1
                query_hits = self.search_client.search(
                    query,
                    max_results=min(3, self.config.max_search_results),
                    metrics_tracker=metrics_tracker,
                )
                for hit in query_hits:
                    if _is_low_value_supporting_hit(hit.url, hit.title, hit.snippet, hit.source_label, ""):
                        _add_rejected(trace, hit.url, hit.source_label, "Low-value source filtered during canonical-site discovery.")
                        continue
                    _add_considered(trace, hit.url, hit.source_label, f"Initial canonical-site search hit from query: {query}")
                    initial_hits.append(hit)

        canonical_website, resolved_via, discovery_warnings = resolve_canonical_website(row, initial_hits)
        warnings.extend(discovery_warnings)

        if canonical_website:
            _add_considered(trace, canonical_website, "Website", "Chosen as canonical website.")
            homepage = _fetch_once(self.session, canonical_website, self.config.http_timeout_seconds, trace, seen_urls, failed_urls, "Website")
            if homepage is not None:
                official_urls = discover_internal_urls(homepage, canonical_website, self.config.max_official_pages)
                for url in official_urls:
                    _add_considered(trace, url, "Website", "Discovered as official-site candidate.")
                    if len(evidence) >= self.config.max_evidence_items:
                        trace["stopping_reason"] = "max_evidence_items_reached"
                        break
                    normalized_url = canonicalize_url(url)
                    if not normalized_url:
                        _add_rejected(trace, url, "Website", "Official candidate URL could not be normalized.")
                        continue
                    if _is_low_value_supporting_hit(normalized_url, "", "", "Website", canonical_website):
                        _add_rejected(trace, normalized_url, "Website", "Low-value official page filtered.")
                        continue
                    if normalized_url == canonicalize_url(canonical_website):
                        page = homepage
                    else:
                        page = _fetch_once(self.session, normalized_url, self.config.http_timeout_seconds, trace, seen_urls, failed_urls, "Website")
                    if page is None:
                        continue
                    if page.extraction_quality == "low":
                        _add_review_reason(trace, "low_quality_extraction")
                        warnings.append(f"Low-quality extraction on official page: {page.final_url}")
                        _add_rejected(trace, page.final_url, "Website", "Official page extraction quality was too weak.")
                        continue
                    record = evidence_from_page(
                        entity_name=row.entity_name,
                        canonical_website=canonical_website,
                        evidence_id=f"official-{len(evidence) + 1}",
                        source_label="Website",
                        source_type="website",
                        page=page,
                    )
                    if record is None:
                        _add_rejected(trace, page.final_url, "Website", "Fetched page did not yield enough readable evidence.")
                        continue
                    evidence.append(record)
            else:
                warnings.append("Canonical website could not be fetched.")
                _add_review_reason(trace, "failed_source_resolution")

        supporting_hits: list = []
        for query in build_search_queries(row.entity_name):
            if len(supporting_hits) >= self.config.max_search_results:
                break
            trace["queries_used"].append(query)
            trace["search_rounds"] += 1
            query_hits = self.search_client.search(
                query,
                max_results=self.config.max_search_results,
                metrics_tracker=metrics_tracker,
            )
            for hit in query_hits:
                if _is_low_value_supporting_hit(hit.url, hit.title, hit.snippet, hit.source_label, canonical_website):
                    _add_rejected(trace, hit.url, hit.source_label, "Low-value search hit filtered.")
                    continue
                domain = compact_domain(hit.url)
                if canonical_website and domain == compact_domain(canonical_website):
                    _add_rejected(trace, hit.url, hit.source_label, "Same-domain search hit filtered in scripted mode.")
                else:
                    _add_considered(trace, hit.url, hit.source_label, f"Supporting search hit from query: {query}")
            supporting_hits.extend(query_hits)

        deduped_hits: list = []
        seen: set[str] = set()
        official_domain = compact_domain(canonical_website)
        for hit in supporting_hits:
            domain = compact_domain(hit.url)
            if hit.url in seen:
                _add_rejected(trace, hit.url, hit.source_label, "Duplicate search hit URL.")
                continue
            if official_domain and domain == official_domain:
                continue
            seen.add(hit.url)
            deduped_hits.append(hit)
            if len(deduped_hits) >= self.config.max_search_results:
                break

        for hit in deduped_hits:
            if len(evidence) >= self.config.max_evidence_items:
                trace["stopping_reason"] = "max_evidence_items_reached"
                break
            page = _fetch_once(self.session, hit.url, self.config.http_timeout_seconds, trace, seen_urls, failed_urls, hit.source_label)
            if page is not None:
                if page.extraction_quality == "low":
                    _add_review_reason(trace, "low_quality_extraction")
                    _add_rejected(trace, page.final_url, hit.source_label, "Supporting page extraction quality was too weak.")
                    continue
                record = evidence_from_page(
                    entity_name=row.entity_name,
                    canonical_website=canonical_website,
                    evidence_id=f"search-{len(evidence) + 1}",
                    source_label=hit.source_label,
                    source_type=hit.source_label.lower(),
                    page=page,
                )
                if record is not None:
                    evidence.append(record)
                    continue
                _add_rejected(trace, page.final_url, hit.source_label, "Fetched supporting page did not yield enough readable evidence.")
            evidence.append(
                evidence_from_search_hit(
                    entity_name=row.entity_name,
                    canonical_website=canonical_website,
                    evidence_id=f"search-{len(evidence) + 1}",
                    hit=hit,
                )
            )

        deduped = dedupe_evidence(evidence)[: self.config.max_evidence_items]
        if canonical_website and all(item.source_label != "Website" for item in deduped):
            _add_review_reason(trace, "failed_source_resolution")
            if not _strong_alternative_official_surface(initial_hits + deduped_hits, canonical_website):
                trace["stopping_reason"] = "failed_source_resolution"
        if not deduped:
            _add_review_reason(trace, "fallback_only_evidence" if supporting_hits else "failed_source_resolution")
        if deduped and all(item.source_label != "Website" for item in deduped):
            _add_review_reason(trace, "fallback_only_evidence")
        if not trace["stopping_reason"]:
            trace["stopping_reason"] = _infer_scripted_stop_reason(deduped, canonical_website, warnings)
        return save_evidence_bundle(
            evidence_path,
            row,
            deduped,
            canonical_website=canonical_website,
            resolved_via=resolved_via,
            warnings=_dedupe_messages(warnings),
            trace=trace,
        )


def dedupe_evidence(evidence: list[EvidenceRecord]) -> list[EvidenceRecord]:
    seen: set[tuple[str, str]] = set()
    deduped: list[EvidenceRecord] = []
    for item in evidence:
        key = (item.url, item.source_label)
        if key in seen:
            continue
        seen.add(key)
        deduped.append(item)
    return deduped


def _infer_scripted_stop_reason(
    evidence: list[EvidenceRecord],
    canonical_website: str,
    warnings: list[str],
) -> str:
    if not canonical_website:
        return "no_canonical_website"
    if not evidence and warnings:
        return "no_evidence_collected"
    if len(evidence) == 0:
        return "collector_exhausted"
    return "collector_completed"


def _fetch_once(session, url: str, timeout_seconds: int, trace: dict, seen_urls: set[str], failed_urls: set[str], source_label: str):
    normalized_url = canonicalize_url(url)
    dedupe_key = url_dedupe_key(normalized_url)
    if not normalized_url:
        _add_rejected(trace, url, source_label, "URL could not be normalized.")
        return None
    if dedupe_key in seen_urls:
        _add_rejected(trace, normalized_url, source_label, "Duplicate normalized URL skipped.")
        return None
    if dedupe_key in failed_urls:
        _add_rejected(trace, normalized_url, source_label, "Previously failed normalized URL skipped.")
        return None
    page = fetch_page(session, normalized_url, timeout_seconds)
    if page is None:
        failed_urls.add(dedupe_key)
        _add_rejected(trace, normalized_url, source_label, "Fetch failed or returned no usable HTML.")
        return None
    final_key = url_dedupe_key(page.final_url)
    if final_key in seen_urls:
        _add_rejected(trace, page.final_url, source_label, "Duplicate final URL skipped after redirect.")
        return None
    seen_urls.add(dedupe_key)
    seen_urls.add(final_key)
    trace["fetched_page_count"] += 1
    trace["urls_fetched"].append(page.final_url)
    return page


def _is_low_value_supporting_hit(
    url: str,
    title: str,
    snippet: str,
    source_label: str,
    canonical_website: str,
) -> bool:
    normalized_url = canonicalize_url(url)
    if not normalized_url:
        return True
    if is_low_value_source_url(normalized_url, title, snippet):
        official_domain = compact_domain(canonical_website)
        if normalized_url.endswith(".pdf") and official_domain and compact_domain(normalized_url) == official_domain:
            return False
        return True
    if source_label == "LinkedIn" and any(token in normalized_url.lower() for token in ("/in/", "/posts/", "/feed/")):
        return True
    return False


def _add_review_reason(trace: dict, reason: str) -> None:
    review_reasons = trace.setdefault("review_reasons", [])
    if reason not in review_reasons:
        review_reasons.append(reason)


def _strong_alternative_official_surface(search_hits, canonical_website: str) -> bool:
    official_domain = compact_domain(canonical_website)
    for hit in search_hits:
        domain = compact_domain(hit.url)
        lowered = hit.url.lower()
        if domain != official_domain or any(token in lowered for token in ("ventures", "portfolio", "invest", "fund", "press", "news")):
            return True
    return False


def _dedupe_messages(values: list[str]) -> list[str]:
    deduped: list[str] = []
    seen: set[str] = set()
    for value in values:
        if value not in seen:
            seen.add(value)
            deduped.append(value)
    return deduped
