from __future__ import annotations

from .evidence_extraction import evidence_from_page, evidence_from_search_hit
from .models import AppConfig, ClassificationDecision, EvidenceBundle, EvidenceRecord, MasterRow
from .page_fetcher import fetch_page, url_dedupe_key
from .web_search import build_search_client, is_low_value_source_url

try:
    import requests
except ImportError:  # pragma: no cover - surfaced when the probe is constructed
    requests = None

if False:  # pragma: no cover
    from .metrics import RowMetricsTracker


MISSING_COMMITMENT_VALUES = {"", "None found", "Unclear"}
PROMISING_ROLES = {"Direct LP", "Not Clear", "Both"}
PROMISING_ENTITY_TYPES = {
    "Asset Owner",
    "Foundation / Endowment",
    "Pension",
    "Family Office",
    "Fund of Funds / Multi-Manager",
    "Insurance",
    "Unclear",
}
PROMISING_RELEVANCE = {"High", "Medium", "Unclear"}
COMMITMENT_TOKENS = (
    "committed",
    "commitment",
    "limited partner",
    " lp ",
    "invested in",
    "investor",
    "anchor investor",
    "fund",
    "final close",
)


class CommitmentProbe:
    """Conditional, capped search pass for named LP commitment evidence."""

    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self.search_client = build_search_client(model=config.search_model)
        if requests is None:
            raise RuntimeError("The requests package is required for commitment probing.")
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": config.user_agent})

    def maybe_probe(
        self,
        row: MasterRow,
        bundle: EvidenceBundle,
        decision: ClassificationDecision,
        metrics_tracker: "RowMetricsTracker | None" = None,
    ) -> tuple[EvidenceBundle, bool]:
        trace = bundle.trace.setdefault("commitment_probe", {})
        if not self.config.commitment_probe_enabled:
            trace["status"] = "disabled"
            return bundle, False
        if self.config.use_mock_llm:
            trace["status"] = "skipped_mock_llm"
            return bundle, False
        if not should_run_commitment_probe(decision.values):
            trace["status"] = "not_triggered"
            return bundle, False

        trace.update({"status": "attempted", "queries": [], "hits_considered": [], "evidence_added": []})
        existing_keys = {url_dedupe_key(item.url) for item in bundle.evidence if item.url}
        records: list[EvidenceRecord] = []
        fetches = 0

        for query in build_commitment_probe_queries(row.entity_name)[: self.config.commitment_probe_max_queries]:
            trace["queries"].append(query)
            bundle.trace.setdefault("queries_used", []).append(query)
            bundle.trace["search_rounds"] = int(bundle.trace.get("search_rounds", 0) or 0) + 1
            hits = self.search_client.search(
                query,
                max_results=self.config.commitment_probe_max_results_per_query,
                metrics_tracker=metrics_tracker,
            )
            for hit in hits:
                key = url_dedupe_key(hit.url)
                if not key or key in existing_keys:
                    continue
                if is_low_value_source_url(hit.url, hit.title, hit.snippet):
                    continue
                score = commitment_hit_score(hit.title, hit.snippet, hit.url)
                trace["hits_considered"].append({"query": query, "url": hit.url, "title": hit.title, "score": score})
                if score < 2:
                    continue
                record: EvidenceRecord | None = None
                if fetches < self.config.commitment_probe_max_fetches:
                    page = fetch_page(self.session, hit.url, self.config.http_timeout_seconds)
                    if page is not None:
                        fetches += 1
                        bundle.trace["fetched_page_count"] = int(bundle.trace.get("fetched_page_count", 0) or 0) + 1
                        bundle.trace.setdefault("urls_fetched", []).append(page.final_url)
                        record = evidence_from_page(
                            entity_name=row.entity_name,
                            canonical_website=bundle.website,
                            evidence_id=f"commitment-probe-{len(records) + 1}",
                            source_label=hit.source_label,
                            source_type=hit.source_label.lower(),
                            page=page,
                        )
                if record is None:
                    record = evidence_from_search_hit(
                        entity_name=row.entity_name,
                        canonical_website=bundle.website,
                        evidence_id=f"commitment-probe-{len(records) + 1}",
                        hit=hit,
                    )
                record.relevant_fields = sorted(set(record.relevant_fields) | {"Specific LP Commitments Found", "LP Commitment Evidence"})
                record.source_reference["retrieval_phase"] = "commitment_probe"
                record.source_reference["commitment_probe_score"] = score
                records.append(record)
                existing_keys.add(key)
                trace["evidence_added"].append(record.evidence_id)

        if not records:
            trace["status"] = "no_commitment_evidence_found"
            return bundle, False

        bundle.evidence.extend(records)
        trace["status"] = "evidence_added"
        return bundle, True


def should_run_commitment_probe(values: dict[str, str]) -> bool:
    commitment_text = str(values.get("Specific LP Commitments Found", "")).strip()
    commitment_evidence = str(values.get("LP Commitment Evidence", "")).strip()
    if commitment_text not in MISSING_COMMITMENT_VALUES and commitment_evidence == "Named external fund commitment found":
        return False
    role = values.get("LP / Adviser Role", "")
    entity_type = values.get("Entity Type", "")
    research_relevance = values.get("Research Relevance", "")
    fund_v_fit = values.get("Fund V Fit", "")
    return (
        role in PROMISING_ROLES
        or entity_type in PROMISING_ENTITY_TYPES
        or research_relevance in PROMISING_RELEVANCE
        or fund_v_fit in {"High", "Medium", "Too Early to Tell"}
    )


def build_commitment_probe_queries(entity_name: str) -> list[str]:
    return [
        f'"{entity_name}" "committed" "Fund"',
        f'"{entity_name}" "limited partner" "Fund"',
        f'"{entity_name}" site:impactalpha.com "Fund"',
    ]


def commitment_hit_score(title: str, snippet: str, url: str) -> int:
    lowered = f" {title} {snippet} {url} ".lower()
    score = sum(1 for token in COMMITMENT_TOKENS if token in lowered)
    if "impactalpha.com" in lowered:
        score += 1
    if any(token in lowered for token in ("foundation", "pension", "endowment", "family office")):
        score += 1
    return score
