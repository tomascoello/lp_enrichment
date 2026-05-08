from __future__ import annotations

from dataclasses import replace
from urllib.parse import urlparse

from .models import ClassificationDecision, EvidenceBundle, MasterRow, QAResult
from .qa import apply_review_logic, validate_decision
from .rationale import format_key_evidence_rationale
from .utils import compact_domain


def build_output_values(
    row: MasterRow,
    bundle: EvidenceBundle,
    decision: ClassificationDecision,
    qa_result: QAResult,
    evidence_path: str,
) -> tuple[dict[str, str], bool, list[str]]:
    """Build spreadsheet output fields from validated classification + QA."""
    adjusted, resolved_website = apply_post_classification_rules(row, decision, bundle)
    final_confidence = _lower_confidence(adjusted.ai_confidence, qa_result.adjusted_ai_confidence)
    adjusted = replace(adjusted, ai_confidence=final_confidence)
    adjusted = ensure_commitment_fields(adjusted)
    issues = validate_decision(adjusted)
    review_recommended, review_notes = apply_review_logic(adjusted, bundle, qa_result)
    review_notes = issues + review_notes

    selected = [item for item in bundle.evidence if item.evidence_id in set(adjusted.selected_source_ids)]
    if not selected:
        selected = bundle.evidence[:3]
    sources = "; ".join(f"{item.source_label}: {item.url}" for item in selected)

    output = {
        "Entity Name": str(bundle.trace.get("canonical_display_name") or row.entity_name),
        "Website": resolved_website,
        **adjusted.values,
        "Sources": sources,
        "Key Evidence / Rationale": format_key_evidence_rationale(adjusted.reasons),
        "AI Confidence": final_confidence,
        "Notes": row.notes,
        "Evidence File": evidence_path,
    }
    return output, review_recommended or bool(issues), review_notes


def ensure_commitment_fields(decision: ClassificationDecision) -> ClassificationDecision:
    """Fill lightweight commitment fields for older or partial classification payloads."""
    values = dict(decision.values)
    reasons = dict(decision.reasons)

    specific_commitments = " ".join(str(values.get("Specific LP Commitments Found", "")).split())
    if not specific_commitments:
        specific_commitments = "None found"
    values["Specific LP Commitments Found"] = specific_commitments

    if values.get("LP Commitment Evidence") not in {
        "Named external fund commitment found",
        "General external-manager allocation evidence only",
        "Only direct / balance-sheet investing found",
        "No specific commitment found",
        "Unclear",
    }:
        values["LP Commitment Evidence"] = "Unclear"
    if not reasons.get("LP Commitment Evidence"):
        reasons["LP Commitment Evidence"] = "The available evidence does not clearly establish the strength of LP commitment evidence."

    if values.get("Impact DDQ Signal") not in {"Strong", "Moderate", "Weak / Not Found", "Unclear"}:
        values["Impact DDQ Signal"] = "Unclear"
    if not reasons.get("Impact DDQ Signal"):
        reasons["Impact DDQ Signal"] = "The available evidence is insufficient to assess impact diligence expectations."

    return replace(decision, values=values, reasons=reasons)


def apply_post_classification_rules(
    row: MasterRow,
    decision: ClassificationDecision,
    bundle: EvidenceBundle,
) -> tuple[ClassificationDecision, str]:
    values = dict(decision.values)
    reasons = dict(decision.reasons)
    review_notes = list(decision.review_notes)
    ai_confidence = decision.ai_confidence
    reconciliation_applied = False
    taxonomy_reconciliation_applied = False
    website_was_ambiguous = False

    supporting_urls = {
        field: distinct_supporting_urls(bundle, field)
        for field in (
            "Entity Type",
            "LP / Adviser Role",
            "Deployment Status",
            "Fund V Fit",
        )
    }
    lp_allocation_urls = direct_lp_supporting_urls(bundle)
    explicit_lp_urls = explicit_official_lp_allocation_urls(bundle)
    gatekeeper_urls = adviser_gatekeeper_supporting_urls(bundle)
    gp_urls = gp_fund_manager_supporting_urls(bundle)
    fof_urls = fund_of_funds_supporting_urls(bundle)
    explicit_deployment_urls = explicit_official_deployment_urls(bundle)
    explicit_type = explicit_entity_type(bundle)

    archetype = decision.archetype

    if explicit_type and values.get("Entity Type") != explicit_type:
        values["Entity Type"] = explicit_type
        reasons["Entity Type"] = explicit_entity_type_reason(explicit_type)
        review_notes.append(f"Entity Type reconciled to {explicit_type} based on explicit official-site language.")
        reconciliation_applied = True
        taxonomy_reconciliation_applied = True

    if values.get("Entity Type") == "Fund of Funds / Multi-Manager" and len(fof_urls) < 1:
        if len(gp_urls) >= 1 or archetype in {"gp_fund_manager", "strategic_corporate_investor_cvc"}:
            values["Entity Type"] = "GP / Fund Manager"
            reasons["Entity Type"] = "The evidence points more strongly to operated funds or vehicles with portfolio activity than to a primary external-manager allocation model."
        else:
            values["Entity Type"] = "Unclear"
            reasons["Entity Type"] = "The evidence does not clearly show a primary external-manager allocation model."
        review_notes.append("Fund of Funds / Multi-Manager downgraded because external-manager allocation evidence was insufficient.")
        reconciliation_applied = True
        taxonomy_reconciliation_applied = True

    if archetype in {"gp_fund_manager", "strategic_corporate_investor_cvc"} and len(gp_urls) >= 1:
        if values.get("Entity Type") not in {"GP / Fund Manager"}:
            values["Entity Type"] = "GP / Fund Manager"
            reasons["Entity Type"] = "The evidence shows operated funds or vehicles plus direct portfolio activity, which fits GP / Fund Manager more cleanly."
            reconciliation_applied = True
            taxonomy_reconciliation_applied = True

    if values.get("LP / Adviser Role") in {"Not Clear", "Probably Not Relevant"} and len(explicit_lp_urls) >= 1:
        values["LP / Adviser Role"] = "Direct LP"
        reasons["LP / Adviser Role"] = "An official source explicitly states LP-style allocation into external funds, managers, or similar third-party investment vehicles."
        reconciliation_applied = True
        taxonomy_reconciliation_applied = True

    if values.get("LP / Adviser Role") == "Direct LP" and len(lp_allocation_urls) < 1 and len(explicit_lp_urls) < 1:
        values["LP / Adviser Role"] = "Probably Not Relevant" if should_prefer_probably_not_relevant(archetype, values) else "Not Clear"
        reasons["LP / Adviser Role"] = (
            "The evidence shows active investing or platform activity, but not LP-style allocation into external funds or managers."
            if values["LP / Adviser Role"] == "Probably Not Relevant"
            else "The evidence shows investing or platform activity, but not clear LP-style allocation into external funds or managers."
        )
        review_notes.append("Direct LP downgraded because external-fund allocation evidence was insufficient.")
        reconciliation_applied = True
        taxonomy_reconciliation_applied = True

    if values.get("LP / Adviser Role") == "Adviser / Gatekeeper" and len(gatekeeper_urls) < 1:
        values["LP / Adviser Role"] = "Probably Not Relevant" if should_prefer_probably_not_relevant(archetype, values) else "Not Clear"
        reasons["LP / Adviser Role"] = (
            "The evidence does not show meaningful gatekeeper behavior for capital owners, and the entity looks more like a non-target investor or operator."
            if values["LP / Adviser Role"] == "Probably Not Relevant"
            else "The evidence does not clearly show selection, evaluation, recommendation, or monitoring work for capital owners."
        )
        review_notes.append("Adviser / Gatekeeper downgraded because gatekeeper-style evidence was insufficient.")
        reconciliation_applied = True
        taxonomy_reconciliation_applied = True

    if values.get("LP / Adviser Role") == "Both":
        if len(lp_allocation_urls) < 1 or len(gatekeeper_urls) < 1 or len(supporting_urls["LP / Adviser Role"]) < 2:
            values["LP / Adviser Role"] = "Not Clear"
            reasons["LP / Adviser Role"] = "The evidence does not provide two distinct supporting URLs confirming both LP-style allocation and gatekeeper activity."
            review_notes.append("Both downgraded because role confirmation threshold was not met.")
            reconciliation_applied = True
            taxonomy_reconciliation_applied = True

    if values.get("LP / Adviser Role") == "Not Clear" and should_prefer_probably_not_relevant(archetype, values):
        values["LP / Adviser Role"] = "Probably Not Relevant"
        reasons["LP / Adviser Role"] = "The evidence suggests the entity is an investor, operator, or GP-style platform rather than an LP, adviser, or gatekeeper for this project."
        reconciliation_applied = True
        taxonomy_reconciliation_applied = True

    if values.get("Fund V Fit") == "High":
        if values.get("LP / Adviser Role") not in {"Direct LP", "Adviser / Gatekeeper", "Both"} or len(supporting_urls["Fund V Fit"]) < 2:
            values["Fund V Fit"] = "Too Early to Tell"
            reasons["Fund V Fit"] = "High fit requires plausible LP, allocator, or gatekeeper relevance supported by at least two distinct URLs."
            review_notes.append("Fund V Fit downgraded because strong LP/allocator/gatekeeper fit was not sufficiently confirmed.")
            reconciliation_applied = True
            taxonomy_reconciliation_applied = True

    if values.get("LP / Adviser Role") == "Probably Not Relevant" and values.get("Fund V Fit") in {"High", "Medium", "Too Early to Tell"}:
        values["Fund V Fit"] = "Low"
        reasons["Fund V Fit"] = "The entity may be useful to understand, but the evidence does not support plausible Fund V relevance as an LP, allocator, or gatekeeper."
        reconciliation_applied = True
        taxonomy_reconciliation_applied = True

    if values.get("Research Relevance") == "High" and values.get("Fund V Fit") in {"Low", "Not Applicable", "Too Early to Tell"}:
        reasons["Research Relevance"] = "The entity appears worth tracking for ecosystem research even if direct fit for this LP-focused project remains limited or uncertain."
    elif values.get("LP / Adviser Role") == "Probably Not Relevant" and values.get("Research Relevance") == "Medium" and values.get("Entity Type") in {"GP / Fund Manager", "Other"}:
        values["Research Relevance"] = "High"
        reasons["Research Relevance"] = "The entity is still useful as an adjacent investor or comparison case for understanding the broader capital-allocation ecosystem."

    if values.get("Research Relevance") == "Unclear" and bundle.evidence:
        values["Research Relevance"] = "Medium" if values.get("Entity Type") in {"Asset Owner", "Adviser / Consultant", "GP / Fund Manager", "Family Office", "Insurance", "Pension", "Foundation / Endowment"} else "Low"
        reasons["Research Relevance"] = "The available evidence is enough to place the entity within the broader research landscape, even if direct project fit remains uncertain."
        reconciliation_applied = True
        taxonomy_reconciliation_applied = True

    if values.get("Deployment Status") in {"Possibly Deploying", "Unclear"} and len(explicit_deployment_urls) >= 1:
        values["Deployment Status"] = "High Confidence Deploying"
        reasons["Deployment Status"] = "An official source explicitly describes direct investing, capital allocation, fund or vehicle operation, or portfolio activity."
        reconciliation_applied = True
        taxonomy_reconciliation_applied = True

    if values.get("Deployment Status") == "High Confidence Deploying" and len(supporting_urls["Deployment Status"]) < 2 and len(explicit_deployment_urls) < 1:
        values["Deployment Status"] = "Possibly Deploying"
        reasons["Deployment Status"] = "The evidence suggests deployment activity, but fewer than two distinct supporting URLs confirm a stronger conclusion."
        review_notes.append("Deployment status downgraded because the strong-confirmation threshold was not met.")
        reconciliation_applied = True
        taxonomy_reconciliation_applied = True

    resolved_website, website_was_ambiguous = resolve_output_website(row, bundle, decision)
    if resolved_website and resolved_website != (bundle.website or row.website):
        review_notes.append("Website output reconciled to the more relevant operating surface used in the evidence.")
        reconciliation_applied = True

    if ai_confidence == "High":
        if (
            values.get("Entity Type") in {"Other", "Unclear"}
            or values.get("LP / Adviser Role") in {"Not Clear"}
            or taxonomy_reconciliation_applied
            or reconciliation_applied and website_was_ambiguous
        ):
            ai_confidence = "Medium"
            review_notes.append("AI Confidence downgraded because taxonomy mapping still required judgment or reconciliation.")

    if ai_confidence == "Medium" and not bundle.evidence:
        ai_confidence = "Low"

    harmonize_commitment_reasons(values, reasons)
    return (
        replace(
            decision,
            values=values,
            reasons=reasons,
            ai_confidence=ai_confidence,
            review_notes=sanitize_review_notes(_dedupe(review_notes), values),
        ),
        resolved_website or bundle.website or row.website,
    )


def has_named_commitment_evidence(values: dict[str, str]) -> bool:
    specific_commitments = values.get("Specific LP Commitments Found", "")
    return (
        values.get("LP Commitment Evidence") == "Named external fund commitment found"
        or specific_commitments not in {"", "None found", "Unclear"}
    )


def harmonize_commitment_reasons(values: dict[str, str], reasons: dict[str, str]) -> None:
    if not has_named_commitment_evidence(values):
        return
    role_reason = reasons.get("LP / Adviser Role", "")
    role_reason_lower = role_reason.casefold()
    if values.get("LP / Adviser Role") in {"Probably Not Relevant", "Not Clear"} and (
        "without explicit mention of allocating" in role_reason_lower
        or "does not show clear evidence" in role_reason_lower
        or "not lp-style allocation" in role_reason_lower
    ):
        reasons["LP / Adviser Role"] = (
            "Named external fund commitments were found, but the broader evidence still points primarily to mission-driven "
            "foundation deployment rather than a repeatable LP allocation program or adviser/gatekeeper role."
        )

    fit_reason = reasons.get("Fund V Fit", "")
    fit_reason_lower = fit_reason.casefold()
    if values.get("Fund V Fit") in {"Low", "Too Early to Tell"} and (
        "does not show clear evidence" in fit_reason_lower
        or "does not support plausible fund v relevance" in fit_reason_lower
        or "not sufficiently confirmed" in fit_reason_lower
    ):
        reasons["Fund V Fit"] = (
            "Named commitments were found, but the evidence does not yet show a Fund V-relevant LP program, allocator relationship, "
            "or gatekeeper role."
        )


def sanitize_review_notes(notes: list[str], values: dict[str, str]) -> list[str]:
    """Drop stale notes that conflict with final post-processing values."""
    has_named_commitments = has_named_commitment_evidence(values)
    filtered: list[str] = []
    for note in notes:
        lowered = note.casefold()
        if lowered.strip() == "pitchbook lookup failed after trigger:":
            continue
        if (
            "impact orientation is clear" in lowered
            or "well documented" in lowered
        ):
            continue
        if has_named_commitments and (
            "no explicit evidence found of external fund commitments" in lowered
            or "no specific commitment" in lowered
            or "rather than allocating to external fund managers" in lowered
        ):
            continue
        filtered.append(note)
    return _dedupe(filtered)


def resolve_output_website(row: MasterRow, bundle: EvidenceBundle, decision: ClassificationDecision) -> tuple[str, bool]:
    role_fields = {"Entity Type", "LP / Adviser Role", "Deployment Status", "Fund V Fit"}
    selected_ids = set(decision.selected_source_ids)
    scored: dict[str, int] = {}
    for item in bundle.evidence:
        if not item.url:
            continue
        if not is_official_source(item, bundle):
            continue
        root = website_root(item.url)
        score = 0
        if item.evidence_id in selected_ids:
            score += 4
        if any(field in item.relevant_fields for field in role_fields):
            score += 3
        lowered = " ".join([item.url.lower(), item.title.lower(), item.snippet.lower()])
        if any(token in lowered for token in ("ventures", "venture", "portfolio", "invest", "fund", "startup")):
            score += 2
        if item.source_label == "Website":
            score += 1
        scored[root] = scored.get(root, 0) + score

    if not scored:
        return bundle.website or row.website, False

    ranked = sorted(scored.items(), key=lambda item: item[1], reverse=True)
    chosen = ranked[0][0]
    ambiguous = len(ranked) > 1 and ranked[0][1] <= ranked[1][1] + 1
    return chosen, ambiguous


def website_root(url: str) -> str:
    parsed = urlparse(url)
    if not parsed.scheme or not parsed.netloc:
        return url
    path = parsed.path.rstrip("/")
    if any(token in path.lower() for token in ("ventures", "venture", "portfolio", "invest", "fund", "startup")):
        return f"{parsed.scheme}://{parsed.netloc}{path}"
    return f"{parsed.scheme}://{parsed.netloc}"


def distinct_supporting_urls(bundle: EvidenceBundle, field_name: str) -> set[str]:
    return {
        item.url
        for item in bundle.evidence
        if field_name in item.relevant_fields and item.url
    }


def direct_lp_supporting_urls(bundle: EvidenceBundle) -> set[str]:
    tokens = (
        "external managers",
        "fund of funds",
        "limited partner",
        "allocates to funds",
        "invests in funds",
        "allocations to venture funds",
        "committed to",
        "commitment to",
        "anchor investor",
        "investor in the fund",
        "investor in fund",
    )
    return _matching_urls(bundle, tokens)


def adviser_gatekeeper_supporting_urls(bundle: EvidenceBundle) -> set[str]:
    tokens = (
        "evaluate managers",
        "select managers",
        "monitor managers",
        "investment committee support",
        "manager selection",
        "advises asset owners",
        "manager due diligence",
        "recommends managers",
    )
    return _matching_urls(bundle, tokens)


def gp_fund_manager_supporting_urls(bundle: EvidenceBundle) -> set[str]:
    tokens = (
        "portfolio companies",
        "our portfolio",
        "fund i",
        "fund ii",
        "venture fund",
        "growth fund",
        "we invest in startups",
        "backs founders",
        "investment vehicle",
    )
    return _matching_urls(bundle, tokens)


def fund_of_funds_supporting_urls(bundle: EvidenceBundle) -> set[str]:
    tokens = (
        "fund of funds",
        "multi-manager",
        "allocates to external managers",
        "manager allocation",
        "selects third-party funds",
        "allocates capital into funds",
    )
    return _matching_urls(bundle, tokens)


def explicit_official_lp_allocation_urls(bundle: EvidenceBundle) -> set[str]:
    tokens = (
        "external managers",
        "fund managers",
        "private funds",
        "third-party funds",
        "third party funds",
        "third-party investment vehicles",
        "third party investment vehicles",
        "external funds",
        "invests through funds",
        "invest through funds",
        "allocates through external managers",
        "allocates to external managers",
        "invests with external managers",
    )
    return _matching_urls(bundle, tokens, official_only=True)


def explicit_official_deployment_urls(bundle: EvidenceBundle) -> set[str]:
    tokens = (
        "invests directly",
        "direct investments",
        "allocates capital",
        "deploys capital",
        "operates a fund",
        "operates funds",
        "operates investment vehicles",
        "manages a fund",
        "manages funds",
        "fund strategy",
        "portfolio companies",
        "our portfolio",
        "investment vehicle",
        "we invest in",
    )
    return _matching_urls(bundle, tokens, official_only=True)


def explicit_entity_type(bundle: EvidenceBundle) -> str:
    type_tokens = {
        "Family Office": ("single-family office", "single family office", "family office"),
        "Insurance": ("insurer", "insurance company", "insurance group"),
        "Pension": ("pension fund", "retirement system", "retirement plan"),
        "Foundation / Endowment": ("foundation", "endowment"),
        "Wealth Manager / Private Bank": ("private bank", "wealth manager", "wealth management"),
        "Adviser / Consultant": ("investment consultant", "advisory firm", "consulting firm"),
    }
    text_by_source = [
        " ".join(
            [
                item.title.lower(),
                item.snippet.lower(),
                item.evidence_summary.lower(),
                item.raw_excerpt.lower(),
            ]
        )
        for item in bundle.evidence
        if is_official_source(item, bundle)
    ]
    joined = " || ".join(text_by_source)
    for entity_type, tokens in type_tokens.items():
        if any(token in joined for token in tokens):
            return entity_type
    return ""


def explicit_entity_type_reason(entity_type: str) -> str:
    reasons = {
        "Family Office": "Official materials explicitly describe the entity as a family office.",
        "Insurance": "Official materials explicitly identify the entity as an insurer or insurance company.",
        "Pension": "Official materials explicitly identify the entity as a pension or retirement-system investor.",
        "Foundation / Endowment": "Official materials explicitly identify the entity as a foundation or endowment.",
        "Wealth Manager / Private Bank": "Official materials explicitly describe a private-bank or wealth-management model.",
        "Adviser / Consultant": "Official materials explicitly describe an advisory or consulting role.",
    }
    return reasons.get(entity_type, "Official materials explicitly identify the entity type.")


def should_prefer_probably_not_relevant(archetype: str, values: dict[str, str]) -> bool:
    return archetype in {"gp_fund_manager", "strategic_corporate_investor_cvc"} or values.get("Entity Type") in {
        "GP / Fund Manager",
        "Insurance",
        "Other",
    }


def is_official_source(item, bundle: EvidenceBundle) -> bool:
    if item.source_label == "Website" or item.source_type == "website":
        return True
    bundle_domain = compact_domain(bundle.website)
    item_domain = compact_domain(item.url or item.domain)
    return bool(bundle_domain and item_domain and bundle_domain == item_domain)


def _matching_urls(bundle: EvidenceBundle, tokens: tuple[str, ...], official_only: bool = False) -> set[str]:
    matched: set[str] = set()
    for item in bundle.evidence:
        if official_only and not is_official_source(item, bundle):
            continue
        lowered = " ".join(
            [
                item.title.lower(),
                item.snippet.lower(),
                item.evidence_summary.lower(),
                item.raw_excerpt.lower(),
            ]
        )
        if any(token in lowered for token in tokens):
            matched.add(item.url)
    return matched


def _dedupe(values: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        normalized = value.strip()
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        result.append(normalized)
    return result


def _lower_confidence(left: str, right: str) -> str:
    order = {"Low": 0, "Medium": 1, "High": 2}
    if order.get(left, 1) <= order.get(right, 1):
        return left
    return right
