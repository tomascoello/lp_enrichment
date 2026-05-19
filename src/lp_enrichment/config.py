from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from .models import AppConfig


def load_config(
    config_path: Path,
    *,
    input_path: Path | None,
    output_path: Path | None,
    entity_override: str | None = None,
    row_index_override: int | None = None,
    row_start_override: int | None = None,
    row_end_override: int | None = None,
    dry_run: bool = False,
    refresh_evidence: bool = False,
    debug_dir: Path | None = None,
) -> tuple[AppConfig, dict[str, Any]]:
    """Load JSON config and merge CLI overrides."""
    data = json.loads(config_path.read_text(encoding="utf-8"))

    resolved_input = input_path or Path(data.get("input_path", "data/input/sample_master.csv"))
    resolved_output = output_path or Path(data.get("output_path", resolved_input))
    evidence_dir = Path(data.get("evidence_dir", "data/evidence"))
    log_dir = Path(data.get("log_dir", "logs"))
    metrics_path = Path(data.get("metrics_path", "data/output/run_metrics.csv"))
    resolved_debug_dir = debug_dir if debug_dir is not None else _optional_path(data.get("debug_dir"))

    env_mock_value = os.environ.get("LP_ENRICHMENT_USE_MOCK_LLM")
    if env_mock_value is None:
        use_mock_llm = bool(data.get("use_mock_llm", False))
    else:
        use_mock_llm = env_mock_value.strip().lower() in {"1", "true", "yes", "on"}

    config = AppConfig(
        input_path=resolved_input,
        output_path=resolved_output,
        evidence_dir=evidence_dir,
        log_dir=log_dir,
        metrics_path=metrics_path,
        debug_dir=resolved_debug_dir,
        worksheet_name=data.get("worksheet_name"),
        model=data.get("model", os.environ.get("LP_ENRICHMENT_MODEL", "gpt-4.1-mini")),
        qa_model=data.get("qa_model", os.environ.get("LP_ENRICHMENT_QA_MODEL", data.get("model", "gpt-4.1-mini"))),
        search_model=data.get("search_model", os.environ.get("LP_ENRICHMENT_SEARCH_MODEL", "gpt-5.4-mini")),
        evidence_model=data.get("evidence_model", os.environ.get("LP_ENRICHMENT_EVIDENCE_MODEL", "gpt-4.1-mini")),
        ranking_model=data.get("ranking_model", os.environ.get("LP_ENRICHMENT_RANKING_MODEL", data.get("evidence_model", "gpt-4.1-mini"))),
        max_evidence_items=int(data.get("max_evidence_items", 8)),
        dry_run=dry_run,
        refresh_evidence=refresh_evidence,
        continue_on_error=bool(data.get("continue_on_error", False)),
        use_mock_llm=use_mock_llm,
        evidence_mode=str(data.get("evidence_mode", "scripted")),
        source_settings=data.get("sources", {}),
        http_timeout_seconds=int(data.get("http_timeout_seconds", 15)),
        user_agent=data.get("user_agent", "ThirdSphereLPEnrichmentBot/0.1"),
        max_official_pages=int(data.get("max_official_pages", 6)),
        max_search_results=int(data.get("max_search_results", 5)),
        max_search_rounds=int(data.get("max_search_rounds", 3)),
        agentic_followup_search_rounds=int(data.get("agentic_followup_search_rounds", 1)),
        max_pages_fetched_total=int(data.get("max_pages_fetched_total", 8)),
        agentic_print_progress=bool(data.get("agentic_print_progress", True)),
        agentic_persist_progress=bool(data.get("agentic_persist_progress", True)),
        qa_mode=str(data.get("qa_mode", "always")),
        pricing_usd_per_1m_tokens={
            str(model_name): {
                "input": float(prices.get("input", 0.0)),
                "cached_input": float(prices.get("cached_input", 0.0)),
                "output": float(prices.get("output", 0.0)),
            }
            for model_name, prices in data.get("pricing_usd_per_1m_tokens", {}).items()
            if isinstance(prices, dict)
        },
        pitchbook_enabled=bool(data.get("pitchbook", {}).get("enabled", False)),
        pitchbook_preflight_enabled=bool(data.get("pitchbook", {}).get("preflight_enabled", True)),
        pitchbook_metrics_path=Path(data.get("pitchbook", {}).get("metrics_path", "data/output/pitchbook_metrics.csv")),
        pitchbook_script_path=Path(data.get("pitchbook", {}).get("script_path", "trials/authenticated_browser/pitchbook_search_trial.py")),
        pitchbook_config_path=Path(data.get("pitchbook", {}).get("config_path", "trials/authenticated_browser/config.json")),
        pitchbook_priority_threshold=int(data.get("pitchbook", {}).get("priority_threshold", 3)),
        pitchbook_priority_entity_names=[str(item) for item in data.get("pitchbook", {}).get("priority_entity_names", [])],
        pitchbook_priority_row_indexes=[int(item) for item in data.get("pitchbook", {}).get("priority_row_indexes", [])],
        pitchbook_priority_source_fields=[str(item) for item in data.get("pitchbook", {}).get("priority_source_fields", ["Source List", "Source", "Priority Source", "Sponsor Priority"])],
        pitchbook_priority_source_values=[str(item) for item in data.get("pitchbook", {}).get("priority_source_values", [])],
        pitchbook_missing_field_targets=[str(item) for item in data.get("pitchbook", {}).get("missing_field_targets", ["Website", "Entity Type", "LP / Adviser Role", "Deployment Status"])],
        commitment_probe_enabled=bool(data.get("commitment_probe", {}).get("enabled", True)),
        commitment_probe_max_queries=int(data.get("commitment_probe", {}).get("max_queries", 3)),
        commitment_probe_max_results_per_query=int(data.get("commitment_probe", {}).get("max_results_per_query", 3)),
        commitment_probe_max_fetches=int(data.get("commitment_probe", {}).get("max_fetches", 2)),
        agentic_escalation_enabled=bool(data.get("agentic_escalation", {}).get("enabled", True)),
        agentic_escalation_only_if_relevant=bool(data.get("agentic_escalation", {}).get("only_if_relevant", True)),
    )

    runtime = {
        "entity_name": entity_override,
        "row_index": row_index_override,
        "row_start": row_start_override,
        "row_end": row_end_override,
    }
    return config, runtime


def _optional_path(value: Any) -> Path | None:
    if not value:
        return None
    return Path(str(value))
