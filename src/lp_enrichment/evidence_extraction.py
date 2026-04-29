from __future__ import annotations

from datetime import datetime, timezone

from .models import EvidenceRecord, FetchedPage, SearchHit
from .page_fetcher import summarize_text
from .utils import compact_domain


def evidence_from_page(
    *,
    entity_name: str,
    canonical_website: str,
    evidence_id: str,
    source_label: str,
    source_type: str,
    page: FetchedPage,
) -> EvidenceRecord | None:
    if page.extraction_quality == "low":
        return None
    snippet = summarize_text(page.text)
    if len(snippet) < 80:
        return None
    return EvidenceRecord(
        evidence_id=evidence_id,
        entity_name=entity_name,
        canonical_website=canonical_website,
        source_type=source_type,
        source_label=source_label,
        url=page.final_url,
        title=page.title,
        snippet=snippet,
        collected_at=datetime.now(timezone.utc).isoformat(),
        published_at=page.published_at,
        domain=page.domain or compact_domain(page.final_url),
        evidence_summary=build_summary(snippet, source_label),
        relevant_fields=infer_relevant_fields(snippet),
        raw_excerpt=snippet,
        confidence=estimate_confidence(source_label, snippet, page.published_at, page.extraction_quality),
    )


def evidence_from_search_hit(
    *,
    entity_name: str,
    canonical_website: str,
    evidence_id: str,
    hit: SearchHit,
) -> EvidenceRecord:
    snippet = " ".join(hit.snippet.split())
    return EvidenceRecord(
        evidence_id=evidence_id,
        entity_name=entity_name,
        canonical_website=canonical_website,
        source_type=hit.source_label.lower(),
        source_label=hit.source_label,
        url=hit.url,
        title=hit.title,
        snippet=snippet,
        collected_at=datetime.now(timezone.utc).isoformat(),
        published_at=hit.published_at,
        domain=hit.domain or compact_domain(hit.url),
        evidence_summary=build_summary(snippet, hit.source_label),
        relevant_fields=infer_relevant_fields(snippet),
        raw_excerpt=snippet,
        confidence=estimate_confidence(hit.source_label, snippet, hit.published_at, "review"),
    )


def infer_relevant_fields(text: str) -> list[str]:
    lowered = text.lower()
    mapping = {
        "Entity Type": ("family office", "foundation", "endowment", "consult", "wealth", "pension", "insurance"),
        "LP / Adviser Role": ("adviser", "advisor", "consult", "invests", "allocator", "limited partner", "manager"),
        "Business Status": ("announced", "today", "currently", "founded", "operates"),
        "Impact Orientation": ("impact", "climate", "sustain", "energy transition", "esg"),
        "Deployment Status": ("invests", "committed capital", "allocation", "portfolio", "fund"),
        "Discretionary Capital Role": ("discretion", "mandate", "client", "allocation"),
        "Research Relevance": ("climate", "impact", "energy", "venture", "private markets"),
        "Fund V Fit": ("fund", "allocation", "strategy", "manager"),
        "Specific LP Commitments Found": ("fund i", "fund ii", "fund iii", "fund iv", "fund v", "committed", "commitment"),
        "LP Commitment Evidence": ("limited partner", "external managers", "fund managers", "invests in funds", "committed capital"),
        "Impact DDQ Signal": ("impact diligence", "impact measurement", "impact report", "outcomes", "reporting", "framework", "ddq"),
    }
    fields = [field for field, tokens in mapping.items() if any(token in lowered for token in tokens)]
    return fields


def build_summary(snippet: str, source_label: str) -> str:
    if not snippet:
        return f"{source_label} source returned limited readable evidence."
    shortened = snippet[:160].rstrip()
    return f"{source_label} evidence: {shortened}"


def estimate_confidence(source_label: str, snippet: str, published_at: str, extraction_quality: str) -> str:
    lowered = source_label.lower()
    if extraction_quality == "low":
        return "Low"
    if extraction_quality == "review":
        return "Low"
    if lowered == "website" and published_at:
        return "High"
    if lowered in {"website", "linkedin"}:
        return "Medium"
    if len(snippet) >= 180:
        return "Medium"
    return "Low"
