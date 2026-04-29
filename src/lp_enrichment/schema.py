from __future__ import annotations

from typing import Final


MASTER_COLUMNS: Final[list[str]] = [
    "Entity Name",
    "Website",
    "Entity Type",
    "LP / Adviser Role",
    "Business Status",
    "Impact Orientation",
    "Deployment Status",
    "Discretionary Capital Role",
    "Research Relevance",
    "Fund V Fit",
    "Specific LP Commitments Found",
    "LP Commitment Evidence",
    "Impact DDQ Signal",
    "Sources",
    "Key Evidence / Rationale",
    "AI Confidence",
    "Notes",
    "Processed At",
    "Evidence File",
    "Human Review Recommended",
    "Review Notes",
]

CLASSIFICATION_FIELDS: Final[list[str]] = [
    "Entity Type",
    "LP / Adviser Role",
    "Business Status",
    "Impact Orientation",
    "Deployment Status",
    "Discretionary Capital Role",
    "Research Relevance",
    "Fund V Fit",
    "LP Commitment Evidence",
    "Impact DDQ Signal",
    "AI Confidence",
]

RATIONALE_FIELDS: Final[list[str]] = [
    "Entity Type",
    "LP / Adviser Role",
    "Business Status",
    "Impact Orientation",
    "Deployment Status",
    "Discretionary Capital Role",
    "Research Relevance",
    "Fund V Fit",
]

ENUM_OPTIONS: Final[dict[str, tuple[str, ...]]] = {
    "Entity Type": (
        "Asset Owner",
        "Adviser / Consultant",
        "Wealth Manager / Private Bank",
        "Fund of Funds / Multi-Manager",
        "Family Office",
        "Foundation / Endowment",
        "Pension",
        "Insurance",
        "GP / Fund Manager",
        "Other",
        "Unclear",
    ),
    "LP / Adviser Role": (
        "Direct LP",
        "Adviser / Gatekeeper",
        "Both",
        "Not Clear",
        "Probably Not Relevant",
    ),
    "Business Status": (
        "Active",
        "Probably Active",
        "Unclear",
        "Probably Inactive",
        "Inactive",
    ),
    "Impact Orientation": (
        "Core Impact",
        "Impact-Adjacent",
        "No Explicit Impact, but Could Execute Client Mandate",
        "No Visible Impact Focus",
        "Unclear",
    ),
    "Deployment Status": (
        "High Confidence Deploying",
        "Possibly Deploying",
        "Probably Not Deploying",
        "Adviser / Non-Direct Deployer",
        "Unclear",
    ),
    "Discretionary Capital Role": (
        "Yes",
        "No",
        "Partial / Sometimes",
        "Unclear",
    ),
    "Research Relevance": ("High", "Medium", "Low", "Unclear"),
    "Fund V Fit": ("High", "Medium", "Low", "Too Early to Tell", "Not Applicable"),
    "LP Commitment Evidence": (
        "Named external fund commitment found",
        "General external-manager allocation evidence only",
        "Only direct / balance-sheet investing found",
        "No specific commitment found",
        "Unclear",
    ),
    "Impact DDQ Signal": ("Strong", "Moderate", "Weak / Not Found", "Unclear"),
    "AI Confidence": ("High", "Medium", "Low"),
}

ARCHETYPE_OPTIONS: Final[tuple[str, ...]] = (
    "institutional_lp_asset_owner",
    "adviser_gatekeeper",
    "gp_fund_manager",
    "strategic_corporate_investor_cvc",
    "other",
)

FIELD_DESCRIPTIONS: Final[dict[str, str]] = {
    "Entity Type": "What kind of organization this is structurally. Use GP / Fund Manager when the entity operates or manages its own funds or vehicles and shows direct portfolio activity. Use Fund of Funds / Multi-Manager only when it primarily allocates into external funds or managers. Use Other only when the taxonomy still does not fit cleanly after reconciliation.",
    "LP / Adviser Role": "How relevant the entity is to the LP / adviser / gatekeeper project lens. Use Direct LP only for LP-style allocation into external funds or managers. Explicit official language about external managers, fund managers, private funds, or similar third-party investment vehicles is strong evidence for Direct LP. Use Adviser / Gatekeeper only when the entity evaluates, selects, recommends, or monitors investments or managers for capital owners. Use Probably Not Relevant for active investors or operators that are not meaningfully LPs, advisers, or gatekeepers for this project.",
    "Business Status": "Current operating status based on public evidence.",
    "Impact Orientation": "Degree to which the entity shows explicit impact orientation versus adjacent or no visible impact focus.",
    "Deployment Status": "Whether the entity appears to be directly deploying capital, only possibly deploying, or acting as an adviser / non-direct deployer. Explicit official language about direct investing, capital allocation, fund or vehicle operation, or portfolio activity can justify stronger deployment classification from one high-signal official source.",
    "Discretionary Capital Role": "Whether the entity appears to exercise discretionary control over capital deployment.",
    "Research Relevance": "How useful the entity is for the broader research goal of understanding the impact-capital ecosystem and diligence expectations, separate from Fund V Fit.",
    "Fund V Fit": "Specific fit for this LP / allocator / gatekeeper project. High requires plausible LP, allocator, or gatekeeper relevance, not merely active investing.",
    "Specific LP Commitments Found": "Named external fund or vehicle commitments found during the normal evidence pass. This is a lightweight captured-evidence field, not an exhaustive commitment database. Use a semicolon-separated list of every named commitment found in the available evidence, or use None found / Unclear.",
    "LP Commitment Evidence": "How concrete the available evidence is that the entity has committed as an LP to external funds, managers, or vehicles. This measures evidence strength, not impact orientation.",
    "Impact DDQ Signal": "Cautious signal that the entity likely uses impact measurement, reporting, or diligence expectations relevant to fundraising. This is inferred from available public evidence and is not proof of a formal DDQ.",
    "AI Confidence": "Confidence in both the factual evidence and the final taxonomy fit. High should be reserved for cases where both are clear and reconciliation was not materially ambiguous.",
}


def classification_json_schema() -> dict[str, object]:
    """Return the JSON schema used for the classification model output."""
    properties: dict[str, object] = {}
    required: list[str] = []
    for field_name in RATIONALE_FIELDS:
        enum_values = list(ENUM_OPTIONS[field_name])
        key = field_name.lower().replace(" / ", "_").replace(" ", "_")
        properties[key] = {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "value": {"type": "string", "enum": enum_values},
                "reason": {"type": "string", "description": "One concise sentence explaining the evidence-based rationale for the selected value."},
            },
            "required": ["value", "reason"],
            "description": FIELD_DESCRIPTIONS[field_name],
        }
        required.append(key)

    properties["specific_lp_commitments_found"] = {
        "type": "string",
        "description": FIELD_DESCRIPTIONS["Specific LP Commitments Found"],
    }
    required.append("specific_lp_commitments_found")

    for field_name, key in (
        ("LP Commitment Evidence", "lp_commitment_evidence"),
        ("Impact DDQ Signal", "impact_ddq_signal"),
    ):
        enum_values = list(ENUM_OPTIONS[field_name])
        properties[key] = {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "value": {"type": "string", "enum": enum_values},
                "reason": {"type": "string", "description": "One concise sentence explaining the evidence-based rationale for the selected value."},
            },
            "required": ["value", "reason"],
            "description": FIELD_DESCRIPTIONS[field_name],
        }
        required.append(key)

    properties["ai_confidence"] = {
        "type": "string",
        "enum": list(ENUM_OPTIONS["AI Confidence"]),
        "description": FIELD_DESCRIPTIONS["AI Confidence"],
    }
    properties["archetype"] = {
        "type": "string",
        "enum": list(ARCHETYPE_OPTIONS),
        "description": "Internal archetype used to bridge evidence to the spreadsheet taxonomy before deterministic reconciliation.",
    }
    properties["review_notes"] = {
        "type": "array",
        "items": {"type": "string"},
    }
    properties["selected_source_ids"] = {
        "type": "array",
        "items": {"type": "string"},
    }
    required.extend(["ai_confidence", "archetype", "review_notes", "selected_source_ids"])

    return {
        "type": "object",
        "additionalProperties": False,
        "properties": properties,
        "required": required,
    }


def qa_json_schema() -> dict[str, object]:
    """Return the JSON schema used for the QA model output."""
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "passes": {"type": "boolean"},
            "issues": {"type": "array", "items": {"type": "string"}},
            "review_recommended": {"type": "boolean"},
            "adjusted_ai_confidence": {"type": "string", "enum": list(ENUM_OPTIONS["AI Confidence"])},
        },
        "required": ["passes", "issues", "review_recommended", "adjusted_ai_confidence"],
    }
