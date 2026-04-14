from __future__ import annotations

import csv
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter
from typing import Any

from .models import AppConfig, MasterRow
from .utils import ensure_parent


METRICS_COLUMNS = [
    "processed_at",
    "row_index",
    "entity_name",
    "evidence_mode",
    "models_used",
    "model_call_count",
    "web_search_call_count",
    "input_tokens",
    "cached_input_tokens",
    "output_tokens",
    "estimated_model_cost_usd",
    "stopping_reason",
    "fetched_page_count",
    "search_rounds",
    "runtime_seconds",
    "success",
    "human_review_recommended",
    "notes_or_errors",
]

PITCHBOOK_METRICS_COLUMNS = [
    "processed_at",
    "row_index",
    "entity_name",
    "uncertainty_trigger",
    "uncertainty_reasons",
    "priority_trigger",
    "priority_score",
    "priority_reasons",
    "pitchbook_attempted",
    "pitchbook_status",
    "match_status",
    "candidate_count",
    "lookup_success",
    "lookup_runtime_seconds",
    "profile_opened",
    "fields_extracted_count",
    "material_identity_change",
    "material_activity_change",
    "material_priority_change",
    "classification_changed",
    "final_human_review_recommended",
    "notes_or_errors",
]


@dataclass(slots=True)
class RowMetricsTracker:
    config: AppConfig
    row: MasterRow
    started_at: float = field(default_factory=perf_counter)
    processed_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    models_used: set[str] = field(default_factory=set)
    model_call_count: int = 0
    web_search_call_count: int = 0
    input_tokens: int = 0
    cached_input_tokens: int = 0
    output_tokens: int = 0
    per_model_usage: dict[str, dict[str, int]] = field(default_factory=dict)

    def record_model_usage(
        self,
        *,
        model: str,
        call_kind: str,
        input_tokens: int = 0,
        cached_input_tokens: int = 0,
        output_tokens: int = 0,
    ) -> None:
        if model:
            self.models_used.add(model)
        self.input_tokens += input_tokens
        self.cached_input_tokens += cached_input_tokens
        self.output_tokens += output_tokens
        usage = self.per_model_usage.setdefault(
            model,
            {"input_tokens": 0, "cached_input_tokens": 0, "output_tokens": 0},
        )
        usage["input_tokens"] += input_tokens
        usage["cached_input_tokens"] += cached_input_tokens
        usage["output_tokens"] += output_tokens
        if call_kind == "web_search":
            self.web_search_call_count += 1
        else:
            self.model_call_count += 1

    def finish(
        self,
        *,
        stopping_reason: str,
        fetched_page_count: int,
        search_rounds: int,
        success: bool,
        human_review_recommended: bool | None,
        notes_or_errors: str,
    ) -> dict[str, str]:
        runtime_seconds = perf_counter() - self.started_at
        estimated_cost = estimate_cost_usd(
            self.config.pricing_usd_per_1m_tokens,
            self.per_model_usage,
        )
        return {
            "processed_at": self.processed_at,
            "row_index": str(self.row.row_index),
            "entity_name": self.row.entity_name,
            "evidence_mode": self.config.evidence_mode,
            "models_used": "|".join(sorted(self.models_used)),
            "model_call_count": str(self.model_call_count),
            "web_search_call_count": str(self.web_search_call_count),
            "input_tokens": str(self.input_tokens),
            "cached_input_tokens": str(self.cached_input_tokens),
            "output_tokens": str(self.output_tokens),
            "estimated_model_cost_usd": f"{estimated_cost:.6f}" if estimated_cost is not None else "",
            "stopping_reason": stopping_reason,
            "fetched_page_count": str(fetched_page_count),
            "search_rounds": str(search_rounds),
            "runtime_seconds": f"{runtime_seconds:.3f}",
            "success": "TRUE" if success else "FALSE",
            "human_review_recommended": (
                ""
                if human_review_recommended is None
                else ("TRUE" if human_review_recommended else "FALSE")
            ),
            "notes_or_errors": notes_or_errors,
        }


def append_metrics_row(path: Path, row: dict[str, str]) -> None:
    ensure_parent(path)
    write_header = not path.exists() or path.stat().st_size == 0
    with path.open("a", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=METRICS_COLUMNS)
        if write_header:
            writer.writeheader()
        writer.writerow({column: row.get(column, "") for column in METRICS_COLUMNS})


def append_pitchbook_metrics_row(path: Path, row: dict[str, str]) -> None:
    ensure_parent(path)
    write_header = not path.exists() or path.stat().st_size == 0
    with path.open("a", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=PITCHBOOK_METRICS_COLUMNS)
        if write_header:
            writer.writeheader()
        writer.writerow({column: row.get(column, "") for column in PITCHBOOK_METRICS_COLUMNS})


def extract_usage_fields(response: Any) -> dict[str, int]:
    usage = getattr(response, "usage", None)
    if usage is None and isinstance(response, dict):
        usage = response.get("usage")
    if usage is None:
        return {"input_tokens": 0, "cached_input_tokens": 0, "output_tokens": 0}

    input_tokens = _read_usage_value(usage, "input_tokens")
    output_tokens = _read_usage_value(usage, "output_tokens")
    input_details = _read_usage_value(usage, "input_tokens_details", default={})
    cached_input_tokens = _read_usage_value(input_details, "cached_tokens")
    return {
        "input_tokens": int(input_tokens or 0),
        "cached_input_tokens": int(cached_input_tokens or 0),
        "output_tokens": int(output_tokens or 0),
    }


def estimate_cost_usd(
    pricing_by_model: dict[str, dict[str, float]],
    per_model_usage: dict[str, dict[str, int]],
) -> float | None:
    if not per_model_usage:
        return 0.0
    if not pricing_by_model:
        return None

    cost = 0.0
    priced_models = 0
    for model, usage in per_model_usage.items():
        pricing = pricing_by_model.get(model)
        if not pricing:
            continue
        priced_models += 1
        cost += (float(usage.get("input_tokens", 0)) / 1_000_000) * float(pricing.get("input", 0.0))
        cost += (float(usage.get("cached_input_tokens", 0)) / 1_000_000) * float(pricing.get("cached_input", 0.0))
        cost += (float(usage.get("output_tokens", 0)) / 1_000_000) * float(pricing.get("output", 0.0))
    if priced_models == 0:
        return None
    return cost


def _read_usage_value(payload: Any, key: str, default: Any = 0) -> Any:
    if hasattr(payload, key):
        return getattr(payload, key)
    if isinstance(payload, dict):
        return payload.get(key, default)
    return default
