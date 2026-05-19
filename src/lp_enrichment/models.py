from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any


@dataclass(slots=True)
class MasterRow:
    row_index: int
    entity_name: str
    website: str = ""
    notes: str = ""
    raw: dict[str, str] = field(default_factory=dict)


@dataclass(slots=True)
class EvidenceRecord:
    evidence_id: str
    entity_name: str
    canonical_website: str
    source_type: str
    source_label: str
    url: str
    title: str
    snippet: str
    collected_at: str
    published_at: str = ""
    domain: str = ""
    evidence_summary: str = ""
    relevant_fields: list[str] = field(default_factory=list)
    raw_excerpt: str = ""
    confidence: str = "Low"
    quality: str = "Low"
    extracted_claim: str = ""
    source_reference: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class EvidenceBundle:
    entity_name: str
    normalized_entity_name: str
    website: str
    collected_at: str
    evidence: list[EvidenceRecord]
    resolved_via: str = "input"
    warnings: list[str] = field(default_factory=list)
    trace: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["evidence"] = [item.to_dict() for item in self.evidence]
        return payload


@dataclass(slots=True)
class PitchBookLookupResult:
    attempted: bool
    triggered: bool
    uncertainty_reasons: list[str] = field(default_factory=list)
    priority_reasons: list[str] = field(default_factory=list)
    priority_score: int = 0
    status: str = "not_attempted"
    match_status: str = ""
    candidate_count: int = 0
    lookup_success: bool = False
    runtime_seconds: float = 0.0
    selected_result_text: str = ""
    selected_result_href: str = ""
    final_url: str = ""
    fields: dict[str, str | None] = field(default_factory=dict)
    candidate_results: list[dict[str, str]] = field(default_factory=list)
    run_dir: str = ""
    notes_or_errors: str = ""
    material_identity_change: bool = False
    material_activity_change: bool = False
    material_priority_change: bool = False
    classification_changed: bool = False


@dataclass(slots=True)
class SearchHit:
    title: str
    url: str
    snippet: str
    source_label: str
    published_at: str = ""
    domain: str = ""


@dataclass(slots=True)
class FetchedPage:
    url: str
    final_url: str
    title: str
    text: str
    domain: str
    links: list[str] = field(default_factory=list)
    published_at: str = ""
    extraction_quality: str = "normal"
    extraction_flags: list[str] = field(default_factory=list)


@dataclass(slots=True)
class ClassificationDecision:
    archetype: str
    values: dict[str, str]
    reasons: dict[str, str]
    ai_confidence: str
    selected_source_ids: list[str]
    review_notes: list[str]


@dataclass(slots=True)
class QAResult:
    passes: bool
    issues: list[str]
    review_recommended: bool
    adjusted_ai_confidence: str


@dataclass(slots=True)
class EnrichedRow:
    row_index: int
    values: dict[str, str]
    human_review_recommended: bool
    review_notes: list[str]
    evidence_path: Path


@dataclass(slots=True)
class AppConfig:
    input_path: Path
    output_path: Path | None
    evidence_dir: Path
    log_dir: Path
    metrics_path: Path
    debug_dir: Path | None = None
    worksheet_name: str | None = None
    model: str = "gpt-4.1-mini"
    qa_model: str = "gpt-4.1-mini"
    search_model: str = "gpt-5.4-mini"
    evidence_model: str = "gpt-4.1-mini"
    ranking_model: str = "gpt-4.1-mini"
    max_evidence_items: int = 8
    dry_run: bool = False
    refresh_evidence: bool = False
    continue_on_error: bool = False
    use_mock_llm: bool = False
    evidence_mode: str = "scripted"
    source_settings: dict[str, Any] = field(default_factory=dict)
    http_timeout_seconds: int = 15
    user_agent: str = "ThirdSphereLPEnrichmentBot/0.1"
    max_official_pages: int = 6
    max_search_results: int = 5
    max_search_rounds: int = 3
    agentic_followup_search_rounds: int = 1
    max_pages_fetched_total: int = 8
    agentic_print_progress: bool = True
    agentic_persist_progress: bool = True
    qa_mode: str = "always"
    pricing_usd_per_1m_tokens: dict[str, dict[str, float]] = field(default_factory=dict)
    pitchbook_enabled: bool = False
    pitchbook_preflight_enabled: bool = True
    pitchbook_browser_available: bool = True
    pitchbook_metrics_path: Path = Path("data/output/pitchbook_metrics.csv")
    pitchbook_script_path: Path = Path("trials/authenticated_browser/pitchbook_search_trial.py")
    pitchbook_config_path: Path = Path("trials/authenticated_browser/config.json")
    pitchbook_priority_threshold: int = 3
    pitchbook_priority_entity_names: list[str] = field(default_factory=list)
    pitchbook_priority_row_indexes: list[int] = field(default_factory=list)
    pitchbook_priority_source_fields: list[str] = field(default_factory=lambda: ["Source List", "Source", "Priority Source", "Sponsor Priority"])
    pitchbook_priority_source_values: list[str] = field(default_factory=list)
    pitchbook_missing_field_targets: list[str] = field(default_factory=lambda: ["Website", "Entity Type", "LP / Adviser Role", "Deployment Status"])
    commitment_probe_enabled: bool = True
    commitment_probe_max_queries: int = 3
    commitment_probe_max_results_per_query: int = 3
    commitment_probe_max_fetches: int = 2
    agentic_escalation_enabled: bool = True
    agentic_escalation_only_if_relevant: bool = True
