from __future__ import annotations

import json
import subprocess
import sys
from urllib.request import urlopen
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter
from typing import Any

from .models import (
    AppConfig,
    ClassificationDecision,
    EvidenceBundle,
    EvidenceRecord,
    MasterRow,
    PitchBookLookupResult,
    QAResult,
)
from .utils import compact_domain


PITCHBOOK_FIELDS = {
    "display_name",
    "entity_type",
    "institution_type",
    "about_or_summary",
    "last_direct_investment_date",
}


def maybe_run_pitchbook_lookup(
    row: MasterRow,
    bundle: EvidenceBundle,
    decision: ClassificationDecision,
    qa_result: QAResult,
    config: AppConfig,
) -> PitchBookLookupResult:
    uncertainty_reasons = compute_uncertainty_reasons(row, bundle, decision, qa_result, config)
    priority_score, priority_reasons = compute_priority(row, bundle, decision, config)
    priority_manual = any(str(reason).startswith("priority_") for reason in priority_reasons)
    triggered = bool(uncertainty_reasons) and bool(
        priority_score >= config.pitchbook_priority_threshold or priority_manual
    )
    if not config.pitchbook_enabled:
        return PitchBookLookupResult(
            attempted=False,
            triggered=False,
            uncertainty_reasons=uncertainty_reasons,
            priority_reasons=priority_reasons,
            priority_score=priority_score,
            status="disabled",
        )
    if config.pitchbook_preflight_enabled and not config.pitchbook_browser_available:
        return PitchBookLookupResult(
            attempted=False,
            triggered=triggered,
            uncertainty_reasons=uncertainty_reasons,
            priority_reasons=priority_reasons,
            priority_score=priority_score,
            status="browser_unavailable",
            notes_or_errors="PitchBook skipped because the Chrome CDP endpoint was unavailable at run start.",
        )
    if not triggered:
        return PitchBookLookupResult(
            attempted=False,
            triggered=False,
            uncertainty_reasons=uncertainty_reasons,
            priority_reasons=priority_reasons,
            priority_score=priority_score,
            status="not_triggered",
        )
    return run_pitchbook_lookup(row, config, uncertainty_reasons, priority_reasons, priority_score)


def pitchbook_browser_is_available(config: AppConfig) -> bool:
    if not config.pitchbook_enabled or not config.pitchbook_preflight_enabled:
        return True
    cdp_url = _read_pitchbook_cdp_url(config.pitchbook_config_path)
    try:
        with urlopen(f"{cdp_url.rstrip('/')}/json/version", timeout=2) as response:
            return response.status < 400
    except Exception:
        return False


def _read_pitchbook_cdp_url(config_path: Path) -> str:
    try:
        payload = json.loads(config_path.read_text(encoding="utf-8"))
    except Exception:
        return "http://127.0.0.1:9222"
    return str(payload.get("cdp_url") or "http://127.0.0.1:9222")


def compute_uncertainty_reasons(
    row: MasterRow,
    bundle: EvidenceBundle,
    decision: ClassificationDecision,
    qa_result: QAResult,
    config: AppConfig,
) -> list[str]:
    reasons: list[str] = []
    trace = bundle.trace or {}
    review_reasons = {str(item) for item in trace.get("review_reasons", [])}
    structurally_resolved = _is_structurally_resolved(bundle, decision)
    if not bundle.website:
        reasons.append("no_official_website_found")
    if trace.get("resolved_via") == "search_ambiguous" or trace.get("stopping_reason") == "failed_source_resolution":
        reasons.append("multiple_plausible_website_entity_matches")
    if is_generic_entity_name(row.entity_name):
        reasons.append("generic_entity_name")
    if decision.values.get("LP / Adviser Role") == "Not Clear":
        reasons.append("institutional_role_unclear")
    if decision.values.get("Entity Type") in {"Unclear", "Other"}:
        reasons.append("unclear_structural_identity")
    if decision.values.get("LP / Adviser Role") in {"Not Clear", "Probably Not Relevant"} and decision.values.get("Entity Type") in {"Unclear", "Other", "Fund of Funds / Multi-Manager", "GP / Fund Manager"}:
        reasons.append("allocator_vs_operator_unclear")
    if decision.values.get("Deployment Status") in {"Unclear", "Probably Not Deploying", "Adviser / Non-Direct Deployer"}:
        reasons.append("no_recent_activity_signal")
    if any(reason in review_reasons for reason in {"failed_source_resolution", "fallback_only_evidence"}):
        reasons.extend(sorted(review_reasons.intersection({"failed_source_resolution", "fallback_only_evidence"})))
    if "low_quality_extraction" in review_reasons and not structurally_resolved:
        reasons.append("low_quality_extraction")
    if qa_result.review_recommended or decision.ai_confidence == "Low":
        reasons.append("model_uncertainty")
    missing_targets = [field for field in config.pitchbook_missing_field_targets if is_missing_target_field(field, row, bundle, decision)]
    if missing_targets:
        reasons.append("high_priority_row_with_key_missing_fields")
    return _dedupe(reasons)


def _is_structurally_resolved(bundle: EvidenceBundle, decision: ClassificationDecision) -> bool:
    trace = bundle.trace or {}
    bucket_status = trace.get("bucket_status", {})
    recent_activity_tier = str(trace.get("recent_activity_tier", "none"))
    website_resolved = bool(bundle.website)
    entity_type_clear = decision.values.get("Entity Type") not in {"", "Unclear", "Other"}
    role_clear = decision.values.get("LP / Adviser Role") not in {"", "Not Clear"}
    deployment_clear = decision.values.get("Deployment Status") not in {"", "Unclear", "Probably Not Deploying", "Adviser / Non-Direct Deployer"}
    identity_bucket_clear = bucket_status.get("identity") == "present"
    role_bucket_clear = bucket_status.get("role") == "present"
    recency_clear = recent_activity_tier in {"operating_official", "parent_official"} or deployment_clear
    return all(
        (
            website_resolved,
            entity_type_clear,
            role_clear,
            identity_bucket_clear,
            role_bucket_clear,
            recency_clear,
        )
    )


def compute_priority(
    row: MasterRow,
    bundle: EvidenceBundle,
    decision: ClassificationDecision,
    config: AppConfig,
) -> tuple[int, list[str]]:
    score = 0
    reasons: list[str] = []
    normalized_name = row.entity_name.strip().casefold()
    if normalized_name in {item.strip().casefold() for item in config.pitchbook_priority_entity_names}:
        reasons.append("priority_entity_name")
    if row.row_index in set(config.pitchbook_priority_row_indexes):
        reasons.append("priority_row_index")
    for field_name in config.pitchbook_priority_source_fields:
        value = row.raw.get(field_name, "")
        if value and value.strip().casefold() in {item.strip().casefold() for item in config.pitchbook_priority_source_values}:
            reasons.append(f"priority_source:{field_name}")
            break

    if decision.values.get("Research Relevance") == "High":
        score += 2
        reasons.append("research_relevance_high")
    elif decision.values.get("Research Relevance") == "Medium":
        score += 1
        reasons.append("research_relevance_medium")

    if decision.values.get("Fund V Fit") in {"High", "Too Early to Tell"}:
        score += 2
        reasons.append("fund_v_fit_promising")

    if any(is_missing_target_field(field, row, bundle, decision) for field in config.pitchbook_missing_field_targets) and decision.values.get("Research Relevance") in {"High", "Medium"}:
        score += 2
        reasons.append("key_missing_fields_on_relevant_row")

    if decision.values.get("LP / Adviser Role") == "Probably Not Relevant":
        score -= 1
        reasons.append("probably_not_relevant_penalty")

    return score, _dedupe(reasons)


def run_pitchbook_lookup(
    row: MasterRow,
    config: AppConfig,
    uncertainty_reasons: list[str],
    priority_reasons: list[str],
    priority_score: int,
) -> PitchBookLookupResult:
    script_path = config.pitchbook_script_path
    config_path = config.pitchbook_config_path
    if not script_path.exists():
        return PitchBookLookupResult(
            attempted=True,
            triggered=True,
            uncertainty_reasons=uncertainty_reasons,
            priority_reasons=priority_reasons,
            priority_score=priority_score,
            status="script_missing",
            notes_or_errors=f"PitchBook script not found: {script_path}",
        )
    if not config_path.exists():
        return PitchBookLookupResult(
            attempted=True,
            triggered=True,
            uncertainty_reasons=uncertainty_reasons,
            priority_reasons=priority_reasons,
            priority_score=priority_score,
            status="config_missing",
            notes_or_errors=f"PitchBook config not found: {config_path}",
        )

    output_dir = _read_pitchbook_output_dir(config_path)
    before = latest_output_dir(output_dir)
    before_mtime = before.stat().st_mtime if before and before.exists() else 0.0
    started = perf_counter()
    command = [sys.executable, str(script_path), "--config", str(config_path), "--entity-name", row.entity_name]
    try:
        result = subprocess.run(command, capture_output=True, text=True, check=False)
    except Exception as exc:
        return PitchBookLookupResult(
            attempted=True,
            triggered=True,
            uncertainty_reasons=uncertainty_reasons,
            priority_reasons=priority_reasons,
            priority_score=priority_score,
            status="subprocess_error",
            runtime_seconds=perf_counter() - started,
            notes_or_errors=str(exc),
        )

    after = latest_output_dir(output_dir)
    runtime_seconds = perf_counter() - started
    run_dir = None
    if after is not None and (before is None or after != before or after.stat().st_mtime > before_mtime):
        run_dir = after
    if run_dir is None:
        return PitchBookLookupResult(
            attempted=True,
            triggered=True,
            uncertainty_reasons=uncertainty_reasons,
            priority_reasons=priority_reasons,
            priority_score=priority_score,
            status="no_artifacts",
            runtime_seconds=runtime_seconds,
            notes_or_errors=(result.stderr or result.stdout).strip(),
        )

    result_path = run_dir / "result.json"
    failure_path = run_dir / "failure.json"
    if result.returncode == 0 and result_path.exists():
        payload = json.loads(result_path.read_text(encoding="utf-8"))
        fields = {key: value for key, value in dict(payload.get("fields", {})).items() if key in PITCHBOOK_FIELDS}
        return PitchBookLookupResult(
            attempted=True,
            triggered=True,
            uncertainty_reasons=uncertainty_reasons,
            priority_reasons=priority_reasons,
            priority_score=priority_score,
            status="success",
            match_status="selected_result",
            candidate_count=len(payload.get("candidate_results", [])),
            lookup_success=True,
            runtime_seconds=runtime_seconds,
            selected_result_text=str(payload.get("selected_result_text", "")),
            selected_result_href=str(payload.get("selected_result_href", "")),
            final_url=str(payload.get("final_url", "")),
            fields=fields,
            candidate_results=[_stringify_candidate(item) for item in payload.get("candidate_results", [])],
            run_dir=str(run_dir),
            notes_or_errors=(result.stdout or "").strip(),
        )

    failure_payload = json.loads(failure_path.read_text(encoding="utf-8")) if failure_path.exists() else {}
    return PitchBookLookupResult(
        attempted=True,
        triggered=True,
        uncertainty_reasons=uncertainty_reasons,
        priority_reasons=priority_reasons,
        priority_score=priority_score,
        status=str(failure_payload.get("error_type", "failed")),
        match_status="failed",
        candidate_count=len(failure_payload.get("candidate_results", [])),
        lookup_success=False,
        runtime_seconds=runtime_seconds,
        final_url=str(failure_payload.get("final_url", "")),
        candidate_results=[_stringify_candidate(item) for item in failure_payload.get("candidate_results", [])],
        run_dir=str(run_dir),
        notes_or_errors=str(failure_payload.get("error_message", "") or result.stderr or result.stdout).strip(),
    )


def merge_pitchbook_evidence(
    row: MasterRow,
    bundle: EvidenceBundle,
    lookup: PitchBookLookupResult,
) -> EvidenceBundle:
    bundle.trace["pitchbook_lookup"] = _lookup_trace_dict(lookup)
    if not lookup.attempted:
        return bundle
    if not lookup.lookup_success:
        bundle.trace.setdefault("review_reasons", [])
        if "pitchbook_lookup_failed" not in bundle.trace["review_reasons"]:
            bundle.trace["review_reasons"].append("pitchbook_lookup_failed")
        bundle.warnings.append(f"PitchBook lookup failed: {lookup.notes_or_errors}")
        return bundle

    records = pitchbook_evidence_records(row, bundle, lookup)
    merged_evidence = list(bundle.evidence) + records
    bundle.evidence = merged_evidence
    if lookup.fields.get("display_name"):
        bundle.trace["canonical_display_name"] = str(lookup.fields["display_name"])
    return bundle


def pitchbook_evidence_records(
    row: MasterRow,
    bundle: EvidenceBundle,
    lookup: PitchBookLookupResult,
) -> list[EvidenceRecord]:
    now = datetime.now(timezone.utc).isoformat()
    run_dir = lookup.run_dir
    profile_url = lookup.final_url
    about = str(lookup.fields.get("about_or_summary") or "")
    records: list[EvidenceRecord] = []

    def add_record(
        evidence_id: str,
        claim: str,
        field_name: str,
        snippet: str,
        quality: str = "High",
        confidence: str = "High",
        source_type: str = "pitchbook_profile",
    ) -> None:
        if not claim:
            return
        records.append(
            EvidenceRecord(
                evidence_id=evidence_id,
                entity_name=row.entity_name,
                canonical_website=bundle.website,
                source_type=source_type,
                source_label="PitchBook",
                url=profile_url,
                title=str(lookup.fields.get("display_name") or row.entity_name),
                snippet=snippet or claim,
                collected_at=now,
                domain=compact_domain(profile_url),
                evidence_summary=claim,
                relevant_fields=[field_name],
                raw_excerpt=about or claim,
                confidence=confidence,
                quality=quality,
                extracted_claim=claim,
                source_reference={
                    "site": "PitchBook",
                    "profile_url": profile_url,
                    "artifact_run_dir": run_dir,
                },
            )
        )

    add_record("pitchbook-display-name", str(lookup.fields.get("display_name") or ""), "Entity Type", about or str(lookup.fields.get("display_name") or ""))
    add_record("pitchbook-entity-type", str(lookup.fields.get("entity_type") or ""), "Entity Type", about or str(lookup.fields.get("entity_type") or ""))
    add_record("pitchbook-institution-type", str(lookup.fields.get("institution_type") or ""), "Entity Type", about or str(lookup.fields.get("institution_type") or ""))
    add_record("pitchbook-summary", about, "Research Relevance", about, quality="Medium", confidence="Medium")
    add_record(
        "pitchbook-last-direct-investment",
        str(lookup.fields.get("last_direct_investment_date") or ""),
        "Deployment Status",
        f"PitchBook shows a last direct investment date of {lookup.fields.get('last_direct_investment_date')}.",
        source_type="pitchbook_direct_investments",
    )
    return records


def apply_pitchbook_targeted_refresh(
    row: MasterRow,
    decision: ClassificationDecision,
    lookup: PitchBookLookupResult,
) -> ClassificationDecision:
    if not lookup.lookup_success:
        if not lookup.attempted:
            return decision
        notes = list(decision.review_notes)
        notes.append(f"PitchBook lookup failed after trigger: {lookup.notes_or_errors}")
        return ClassificationDecision(
            archetype=decision.archetype,
            values=dict(decision.values),
            reasons=dict(decision.reasons),
            ai_confidence=decision.ai_confidence,
            selected_source_ids=list(decision.selected_source_ids),
            review_notes=_dedupe(notes),
        )

    values = dict(decision.values)
    reasons = dict(decision.reasons)
    notes = list(decision.review_notes)
    ai_confidence = decision.ai_confidence
    changed = False
    identity_changed = False
    activity_changed = False

    mapped_type = map_pitchbook_entity_type(
        str(lookup.fields.get("entity_type") or ""),
        str(lookup.fields.get("institution_type") or ""),
    )
    if mapped_type and values.get("Entity Type") != mapped_type:
        values["Entity Type"] = mapped_type
        reasons["Entity Type"] = "PitchBook profile structure and institution type provide a clearer entity-type identification."
        notes.append(f"PitchBook refreshed Entity Type to {mapped_type}.")
        changed = True
        identity_changed = True

    if str(lookup.fields.get("entity_type") or "").strip().casefold() == "limited partner" and values.get("LP / Adviser Role") == "Not Clear":
        values["LP / Adviser Role"] = "Direct LP"
        reasons["LP / Adviser Role"] = "PitchBook identifies the entity as a limited partner, which supports LP-style identity more directly than the public evidence alone."
        notes.append("PitchBook refreshed LP / Adviser Role to Direct LP.")
        changed = True
        identity_changed = True

    if lookup.fields.get("last_direct_investment_date"):
        if values.get("Deployment Status") != "High Confidence Deploying":
            values["Deployment Status"] = "High Confidence Deploying"
            reasons["Deployment Status"] = "PitchBook provides a direct investment date, which is a concrete signal of recent direct investment activity."
            notes.append("PitchBook strengthened Deployment Status using the last direct investment date.")
            changed = True
            activity_changed = True
        values["Business Status"] = "Active"
        reasons["Business Status"] = "PitchBook profile presence with current direct investment activity supports active status."
        changed = True
        activity_changed = True

    if changed and ai_confidence == "Low":
        ai_confidence = "Medium"
        notes.append("PitchBook improved structural identity or activity evidence, but confidence remains capped at Medium.")

    result = ClassificationDecision(
        archetype=decision.archetype,
        values=values,
        reasons=reasons,
        ai_confidence=ai_confidence,
        selected_source_ids=list(decision.selected_source_ids) + [record_id for record_id in pitchbook_selected_source_ids(lookup)],
        review_notes=_dedupe(notes),
    )
    lookup.material_identity_change = identity_changed
    lookup.material_activity_change = activity_changed
    lookup.classification_changed = changed
    lookup.material_priority_change = identity_changed or activity_changed
    return result


def map_pitchbook_entity_type(entity_type: str, institution_type: str) -> str:
    lowered_entity = entity_type.strip().casefold()
    lowered_institution = institution_type.strip().casefold()
    if "family office" in lowered_institution:
        return "Family Office"
    if any(token in lowered_institution for token in ("insurer", "insurance")):
        return "Insurance"
    if any(token in lowered_institution for token in ("pension", "retirement")):
        return "Pension"
    if any(token in lowered_institution for token in ("foundation", "endowment")):
        return "Foundation / Endowment"
    if lowered_entity in {"limited partner", "lp"}:
        return "Asset Owner"
    if any(token in lowered_entity for token in ("fund manager", "general partner", "venture capital", "private equity")):
        return "GP / Fund Manager"
    if any(token in lowered_entity for token in ("advisor", "adviser", "consultant")):
        return "Adviser / Consultant"
    return ""


def pitchbook_selected_source_ids(lookup: PitchBookLookupResult) -> list[str]:
    selected = []
    if lookup.fields.get("entity_type"):
        selected.append("pitchbook-entity-type")
    if lookup.fields.get("institution_type"):
        selected.append("pitchbook-institution-type")
    if lookup.fields.get("last_direct_investment_date"):
        selected.append("pitchbook-last-direct-investment")
    return selected


def is_generic_entity_name(value: str) -> bool:
    tokens = [token.casefold() for token in value.replace("(", " ").replace(")", " ").replace("/", " ").split() if token.strip()]
    if len(tokens) <= 1:
        return True
    generic_modifiers = {"north", "south", "east", "west", "blue", "green", "summit", "bridge", "harbor", "global", "capital", "partners", "ventures", "group", "point", "bay", "ocean", "star"}
    if len(tokens) == 2 and all(token in generic_modifiers for token in tokens):
        return True
    return False


def is_missing_target_field(field_name: str, row: MasterRow, bundle: EvidenceBundle, decision: ClassificationDecision) -> bool:
    if field_name == "Website":
        return not bundle.website
    value = decision.values.get(field_name, "")
    return value in {"", "Unclear", "Not Clear"}


def latest_output_dir(path: Path) -> Path | None:
    if not path.exists():
        return None
    dirs = [item for item in path.iterdir() if item.is_dir()]
    if not dirs:
        return None
    return max(dirs, key=lambda item: item.stat().st_mtime)


def _read_pitchbook_output_dir(config_path: Path) -> Path:
    payload = json.loads(config_path.read_text(encoding="utf-8"))
    value = payload.get("output_dir", "trials/authenticated_browser/output")
    path = Path(value)
    if path.is_absolute():
        return path
    return config_path.parents[2] / path


def _stringify_candidate(item: dict[str, Any]) -> dict[str, str]:
    return {str(key): "" if value is None else str(value) for key, value in item.items()}


def _lookup_trace_dict(lookup: PitchBookLookupResult) -> dict[str, Any]:
    return {
        "status": lookup.status,
        "triggered": lookup.triggered,
        "uncertainty_reasons": lookup.uncertainty_reasons,
        "priority_reasons": lookup.priority_reasons,
        "priority_score": lookup.priority_score,
        "match_status": lookup.match_status,
        "candidate_count": lookup.candidate_count,
        "lookup_success": lookup.lookup_success,
        "runtime_seconds": round(lookup.runtime_seconds, 3),
        "selected_result_text": lookup.selected_result_text,
        "selected_result_href": lookup.selected_result_href,
        "final_url": lookup.final_url,
        "run_dir": lookup.run_dir,
        "notes_or_errors": lookup.notes_or_errors,
    }


def _dedupe(values: list[str]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        normalized = value.strip()
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        result.append(normalized)
    return result
