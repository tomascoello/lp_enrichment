from __future__ import annotations

from .models import ClassificationDecision, EvidenceBundle, QAResult
from .schema import CLASSIFICATION_FIELDS, ENUM_OPTIONS


LP_COMMITMENT_SUPPORTING_VALUES = {
    "Named external fund commitment found",
    "General external-manager allocation evidence only",
}


def validate_decision(decision: ClassificationDecision) -> list[str]:
    """Local schema validation before or after model QA."""
    issues: list[str] = []
    for field_name in CLASSIFICATION_FIELDS:
        value = decision.ai_confidence if field_name == "AI Confidence" else decision.values.get(field_name, "")
        allowed = ENUM_OPTIONS[field_name]
        if value not in allowed:
            issues.append(f"Invalid value for {field_name}: {value!r}")
    for field_name in decision.values:
        if field_name not in ENUM_OPTIONS or field_name == "AI Confidence":
            continue
        if not decision.reasons.get(field_name):
            issues.append(f"Missing rationale sentence for {field_name}.")
    return issues


def apply_review_logic(decision: ClassificationDecision, bundle: EvidenceBundle, qa_result: QAResult) -> tuple[bool, list[str]]:
    """Implement the AGENTS.md review-flag logic conservatively."""
    notes = list(decision.review_notes) + list(qa_result.issues) + list(bundle.warnings)
    trace = bundle.trace or {}
    review_reasons = [str(item) for item in trace.get("review_reasons", [])]
    unclear_count = sum(1 for value in decision.values.values() if value == "Unclear")
    review = qa_result.review_recommended or decision.ai_confidence == "Low" or unclear_count > 2

    if decision.values.get("Deployment Status") == "Possibly Deploying":
        notes.append("Deployment status is cautious and may still be inference-sensitive.")
        review = True
    if decision.values.get("Discretionary Capital Role") == "Unclear":
        notes.append("Discretionary capital role remains ambiguous.")
        review = True
    if decision.values.get("LP / Adviser Role") in {"Both", "Not Clear"}:
        notes.append("LP versus adviser role is not fully resolved.")
        review = True
    if (
        decision.values.get("LP / Adviser Role") == "Direct LP"
        and decision.values.get("LP Commitment Evidence") not in LP_COMMITMENT_SUPPORTING_VALUES
    ):
        notes.append("Direct LP classification lacks named commitment or external-manager allocation evidence.")
        review = True
    if len(bundle.evidence) < 2:
        notes.append("Evidence set is thin; review recommended.")
        review = True
    if review_reasons:
        notes.extend(review_reasons)
        review = True
    if trace.get("stopping_reason") in {"failed_source_resolution", "fallback_search_evidence_only"}:
        notes.append(f"Collector stopped with {trace.get('stopping_reason')}.")
        review = True
    pitchbook_lookup = trace.get("pitchbook_lookup", {}) if isinstance(trace, dict) else {}
    if pitchbook_lookup.get("triggered") and not pitchbook_lookup.get("lookup_success"):
        notes.append("PitchBook was triggered but did not resolve the row.")
        review = True

    deduped_notes: list[str] = []
    seen: set[str] = set()
    for note in notes:
        normalized = note.strip()
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        deduped_notes.append(normalized)
    return review, deduped_notes
