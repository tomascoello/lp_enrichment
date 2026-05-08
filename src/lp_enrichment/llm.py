from __future__ import annotations

import json
import os
from dataclasses import replace
from typing import Any

from .metrics import RowMetricsTracker, extract_usage_fields
from .models import ClassificationDecision, EvidenceBundle, MasterRow, QAResult
from .schema import classification_json_schema, qa_json_schema


class ResponsesClient:
    """OpenAI Responses API wrapper with a mock fallback for local review."""

    def __init__(self, *, model: str, qa_model: str, use_mock: bool = False) -> None:
        self.model = model
        self.qa_model = qa_model
        self.use_mock = use_mock or not os.environ.get("OPENAI_API_KEY")

    def classify(
        self,
        row: MasterRow,
        bundle: EvidenceBundle,
        metrics_tracker: RowMetricsTracker | None = None,
    ) -> ClassificationDecision:
        if self.use_mock:
            return _mock_classification(row, bundle)

        payload = self._responses_create(
            model=self.model,
            schema_name="lp_enrichment_classification",
            schema=classification_json_schema(),
            instructions=_classification_prompt(row, bundle),
            call_kind="classification",
            metrics_tracker=metrics_tracker,
        )
        return _parse_classification_payload(payload)

    def qa(
        self,
        row: MasterRow,
        bundle: EvidenceBundle,
        decision: ClassificationDecision,
        metrics_tracker: RowMetricsTracker | None = None,
    ) -> QAResult:
        if self.use_mock:
            return _mock_qa(decision, bundle)

        payload = self._responses_create(
            model=self.qa_model,
            schema_name="lp_enrichment_qa",
            schema=qa_json_schema(),
            instructions=_qa_prompt(row, bundle, decision),
            call_kind="qa",
            metrics_tracker=metrics_tracker,
        )
        return QAResult(
            passes=bool(payload["passes"]),
            issues=[str(item) for item in payload.get("issues", [])],
            review_recommended=bool(payload["review_recommended"]),
            adjusted_ai_confidence=str(payload["adjusted_ai_confidence"]),
        )

    def extract_commitment_update(
        self,
        row: MasterRow,
        bundle: EvidenceBundle,
        decision: ClassificationDecision,
        metrics_tracker: RowMetricsTracker | None = None,
    ) -> ClassificationDecision:
        if self.use_mock:
            return decision

        payload = self._responses_create(
            model=self.model,
            schema_name="lp_commitment_update",
            schema=_commitment_update_json_schema(),
            instructions=_commitment_update_prompt(row, bundle, decision),
            call_kind="commitment_update",
            metrics_tracker=metrics_tracker,
        )
        values = dict(decision.values)
        reasons = dict(decision.reasons)
        values["Specific LP Commitments Found"] = str(payload["specific_lp_commitments_found"])
        for payload_key, field_name in (
            ("lp_commitment_evidence", "LP Commitment Evidence"),
            ("impact_ddq_signal", "Impact DDQ Signal"),
        ):
            entry = payload[payload_key]
            values[field_name] = str(entry["value"])
            reasons[field_name] = str(entry["reason"])
        selected_ids = list(decision.selected_source_ids)
        for evidence_id in payload.get("selected_source_ids", []):
            text_id = str(evidence_id)
            if text_id not in selected_ids:
                selected_ids.append(text_id)
        return replace(decision, values=values, reasons=reasons, selected_source_ids=selected_ids)

    def _responses_create(
        self,
        *,
        model: str,
        schema_name: str,
        schema: dict[str, Any],
        instructions: str,
        call_kind: str,
        metrics_tracker: RowMetricsTracker | None,
    ) -> dict[str, Any]:
        try:
            from openai import OpenAI
        except ImportError as exc:
            raise RuntimeError("The openai package is required for live model calls.") from exc

        client = OpenAI()
        response = client.responses.create(
            model=model,
            input=[
                {
                    "role": "system",
                    "content": [{"type": "input_text", "text": "You are a cautious LP enrichment analyst. Return valid JSON only."}],
                },
                {
                    "role": "user",
                    "content": [{"type": "input_text", "text": instructions}],
                },
            ],
            text={
                "format": {
                    "type": "json_schema",
                    "name": schema_name,
                    "schema": schema,
                    "strict": True,
                }
            },
        )
        if metrics_tracker is not None:
            usage = extract_usage_fields(response)
            metrics_tracker.record_model_usage(model=model, call_kind=call_kind, **usage)
        text = getattr(response, "output_text", "") or ""
        if not text:
            raise RuntimeError("OpenAI Responses API returned no structured output text.")
        return json.loads(text)


def _classification_prompt(row: MasterRow, bundle: EvidenceBundle) -> str:
    evidence_lines = []
    for item in bundle.evidence:
        published_at = f" | published {item.published_at}" if item.published_at else ""
        evidence_lines.append(
            f"[{item.evidence_id}] {item.source_label} | {item.url}{published_at} | {item.snippet}"
        )
    evidence_block = "\n".join(evidence_lines) if evidence_lines else "[none]"
    return f"""
Classify this entity into the fixed LP enrichment schema.

Entity name: {row.entity_name}
Website: {row.website or "Unknown"}
Notes: {row.notes or "None"}

Rules:
- Prefer direct evidence over inference.
- Prefer recent evidence over stale evidence.
- Project lens:
  - The goal is not simply to identify active investors.
  - Focus on LPs, advisers, gatekeepers, and adjacent actors that shape capital allocation or impact diligence expectations.
- Website = the most relevant official operating website or page for understanding the entity's investment role, not merely the seed domain.
- Entity Type:
  - Asset Owner = entity primarily owns or invests its own institutional balance-sheet capital.
  - Adviser / Consultant = entity primarily advises capital owners on investments or mandates.
  - Wealth Manager / Private Bank = entity manages or advises wealthy individual or private-client capital.
  - Fund of Funds / Multi-Manager = entity primarily allocates capital into external funds or managers.
  - GP / Fund Manager = entity operates or manages its own funds, vehicles, or strategies and shows direct portfolio activity.
  - Other = relevant entity that still does not fit the taxonomy cleanly after reconciliation.
- Do not infer direct LP status from generic investment-advisory language.
- LP / Adviser Role:
  - Direct LP = allocates capital into external funds or managers.
  - Adviser / Gatekeeper = helps capital owners evaluate, select, recommend, or monitor managers or investments.
  - Both requires evidence of both roles.
  - Probably Not Relevant = may be an investor or operator, but not meaningfully an LP, adviser, or gatekeeper for this project.
- If an official source explicitly says the entity allocates or invests through external managers, fund managers, private funds, or similar third-party investment vehicles, treat that as strong positive evidence for Direct LP even from one high-signal official source.
- Do not use "Both" just because the entity provides startup, ecosystem, or portfolio support.
- Do not use Fund of Funds / Multi-Manager unless the evidence shows the entity mainly allocates into external funds or managers.
- If the entity operates its own funds or vehicles and shows portfolio companies, prefer GP / Fund Manager.
- Research Relevance = usefulness for the broader research goal of understanding the impact-capital ecosystem and diligence expectations.
- Fund V Fit = plausibility as a Fund V-relevant LP, allocator, or gatekeeper target for this specific project.
- Research Relevance and Fund V Fit are separate.
- Fund V Fit = High requires plausible LP / allocator / gatekeeper fit, not just active investing.
- Specific LP Commitments Found = every named external fund or vehicle commitment found in the available evidence, formatted as a semicolon-separated list.
- Do not abbreviate the commitments list with "+ more"; if evidence names multiple commitments, list all named commitments found in the evidence.
- If no named external fund or vehicle commitment appears in the evidence, use "None found"; if the evidence hints at commitments but cannot name them, use "Unclear".
- LP Commitment Evidence = evidence strength for LP-style commitments, separate from Impact Orientation.
- Impact DDQ Signal = cautious signal of likely impact measurement, reporting, or impact diligence expectations; do not claim a formal DDQ unless the evidence supports it.
- Do not perform or imply exhaustive commitment research; only classify and summarize commitments already visible in the evidence block.
- AI Confidence = confidence in both the factual evidence and the taxonomy mapping. High only when both are clean.
- If an official source explicitly says the entity invests directly, allocates capital, operates funds or vehicles, or shows portfolio activity, that can support High Confidence Deploying from one high-signal official source.
- Official source primarily means the official website, official subpages, or official press releases. LinkedIn can support interpretation but should not usually trigger the strongest deterministic overrides by itself.
- Do not infer deployment from old or marketing-heavy language alone.
- Use Not Clear only when the role or category is genuinely ambiguous, not as a default fallback.
- Use Other only when no existing entity type fits cleanly after reconciliation.
- When uncertain, prefer cautious values, lower confidence, and review notes.
- Each reason must be a single concise sentence.

Evidence:
{evidence_block}
""".strip()


def _qa_prompt(row: MasterRow, bundle: EvidenceBundle, decision: ClassificationDecision) -> str:
    evidence_lines = [f"[{item.evidence_id}] {item.source_label} | {item.url} | {item.snippet}" for item in bundle.evidence]
    decision_lines = [
        f"{field}: {value} | {decision.reasons.get(field, 'Captured output field without separate rationale.')}"
        for field, value in decision.values.items()
    ]
    return f"""
Review this LP enrichment classification for support, caution, and schema consistency.

Entity name: {row.entity_name}
Evidence:
{chr(10).join(evidence_lines) if evidence_lines else "[none]"}

Classification:
{chr(10).join(decision_lines)}

AI Confidence: {decision.ai_confidence}

QA checks:
- every non-empty classification field has at least some evidence support
- rationale does not overclaim
- confidence matches evidence quality and recency
- use cautious values and review when evidence is insufficient
""".strip()


def _commitment_update_json_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "specific_lp_commitments_found": {
                "type": "string",
                "description": "Every named external fund or vehicle commitment found in the commitment-probe evidence, semicolon-separated, or None found / Unclear.",
            },
            "lp_commitment_evidence": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "value": {
                        "type": "string",
                        "enum": [
                            "Named external fund commitment found",
                            "General external-manager allocation evidence only",
                            "Only direct / balance-sheet investing found",
                            "No specific commitment found",
                            "Unclear",
                        ],
                    },
                    "reason": {"type": "string"},
                },
                "required": ["value", "reason"],
            },
            "impact_ddq_signal": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "value": {"type": "string", "enum": ["Strong", "Moderate", "Weak / Not Found", "Unclear"]},
                    "reason": {"type": "string"},
                },
                "required": ["value", "reason"],
            },
            "selected_source_ids": {"type": "array", "items": {"type": "string"}},
        },
        "required": [
            "specific_lp_commitments_found",
            "lp_commitment_evidence",
            "impact_ddq_signal",
            "selected_source_ids",
        ],
    }


def _commitment_update_prompt(row: MasterRow, bundle: EvidenceBundle, decision: ClassificationDecision) -> str:
    commitment_evidence = [
        item
        for item in bundle.evidence
        if item.source_reference.get("retrieval_phase") == "commitment_probe"
        or "Specific LP Commitments Found" in item.relevant_fields
        or "LP Commitment Evidence" in item.relevant_fields
    ]
    evidence_lines = [
        f"[{item.evidence_id}] {item.source_label} | {item.url} | {item.title} | {item.snippet}"
        for item in commitment_evidence
    ]
    return f"""
Update only the lightweight LP commitment fields for this entity.

Entity name: {row.entity_name}
Current LP / Adviser Role: {decision.values.get("LP / Adviser Role", "")}
Current Specific LP Commitments Found: {decision.values.get("Specific LP Commitments Found", "")}

Rules:
- Use only the evidence below.
- List every named external fund or vehicle commitment found in the evidence as a semicolon-separated list.
- Do not abbreviate with "+ more".
- If no named commitment appears, use "None found".
- If evidence hints at commitments but does not name them, use "Unclear".
- Impact DDQ Signal is only a cautious signal from this evidence, not proof of a formal DDQ.

Evidence:
{chr(10).join(evidence_lines) if evidence_lines else "[none]"}
""".strip()


def _parse_classification_payload(payload: dict[str, Any]) -> ClassificationDecision:
    values: dict[str, str] = {}
    reasons: dict[str, str] = {}
    field_map = {
        "entity_type": "Entity Type",
        "lp_adviser_role": "LP / Adviser Role",
        "business_status": "Business Status",
        "impact_orientation": "Impact Orientation",
        "deployment_status": "Deployment Status",
        "discretionary_capital_role": "Discretionary Capital Role",
        "research_relevance": "Research Relevance",
        "fund_v_fit": "Fund V Fit",
        "lp_commitment_evidence": "LP Commitment Evidence",
        "impact_ddq_signal": "Impact DDQ Signal",
    }
    for payload_key, field_name in field_map.items():
        entry = payload[payload_key]
        values[field_name] = str(entry["value"])
        reasons[field_name] = str(entry["reason"])
    values["Specific LP Commitments Found"] = str(payload["specific_lp_commitments_found"])
    return ClassificationDecision(
        archetype=str(payload["archetype"]),
        values=values,
        reasons=reasons,
        ai_confidence=str(payload["ai_confidence"]),
        selected_source_ids=[str(item) for item in payload.get("selected_source_ids", [])],
        review_notes=[str(item) for item in payload.get("review_notes", [])],
    )


def _mock_classification(row: MasterRow, bundle: EvidenceBundle) -> ClassificationDecision:
    snippets = " ".join(item.snippet.lower() for item in bundle.evidence)
    if "corporate venture" in snippets or "cvc" in snippets:
        archetype = "strategic_corporate_investor_cvc"
    elif "fund" in snippets and "portfolio" in snippets:
        archetype = "gp_fund_manager"
    elif "adviser" in snippets or "consult" in snippets:
        archetype = "adviser_gatekeeper"
    elif "pension" in snippets or "endowment" in snippets or "foundation" in snippets or "family office" in snippets:
        archetype = "institutional_lp_asset_owner"
    else:
        archetype = "other"

    if "family office" in snippets:
        entity_type = "Family Office"
    elif "foundation" in snippets or "endowment" in snippets:
        entity_type = "Foundation / Endowment"
    elif "portfolio" in snippets and ("fund" in snippets or "ventures" in snippets or "capital" in snippets):
        entity_type = "GP / Fund Manager"
    elif "consult" in snippets or "adviser" in snippets:
        entity_type = "Adviser / Consultant"
    else:
        entity_type = "Unclear"

    if "adviser" in snippets or "consult" in snippets:
        role = "Adviser / Gatekeeper"
        deployment = "Adviser / Non-Direct Deployer"
        discretionary = "No"
    elif "allocates to funds" in snippets or "limited partner" in snippets or "invests in funds" in snippets or "external managers" in snippets:
        role = "Direct LP"
        deployment = "Possibly Deploying"
        discretionary = "Partial / Sometimes" if "client mandate" in snippets else "Yes"
    else:
        role = "Not Clear"
        deployment = "Unclear"
        discretionary = "Unclear"

    if "impact" in snippets and "mandate" in snippets:
        impact = "No Explicit Impact, but Could Execute Client Mandate"
    elif "impact" in snippets or "climate" in snippets:
        impact = "Impact-Adjacent"
    else:
        impact = "Unclear"

    business_status = "Active" if bundle.evidence else "Unclear"
    relevance = "High" if "climate" in snippets or "energy transition" in snippets else "Medium" if bundle.evidence else "Unclear"
    fit = "Medium" if role in {"Direct LP", "Adviser / Gatekeeper"} else "Low" if relevance in {"High", "Medium"} else "Too Early to Tell"
    confidence = "Low" if len(bundle.evidence) < 2 or entity_type == "Unclear" else "Medium"
    named_commitment_tokens = ("fund i", "fund ii", "fund iii", "fund iv", "fund v", "ventures fund", "impact fund")
    specific_commitments = "Unclear" if any(token in snippets for token in named_commitment_tokens) else "None found"
    if "limited partner" in snippets or "invests in funds" in snippets or "external managers" in snippets:
        lp_commitment_evidence = "General external-manager allocation evidence only"
    elif specific_commitments == "Unclear":
        lp_commitment_evidence = "Named external fund commitment found"
    elif "direct investments" in snippets or "invests directly" in snippets or "portfolio companies" in snippets:
        lp_commitment_evidence = "Only direct / balance-sheet investing found"
    else:
        lp_commitment_evidence = "No specific commitment found"
    if "impact report" in snippets or "outcomes" in snippets or "measurement" in snippets or "program-related investment" in snippets or "pri" in snippets:
        impact_ddq_signal = "Strong"
    elif "impact" in snippets or "climate" in snippets or "sustainability" in snippets:
        impact_ddq_signal = "Moderate"
    elif bundle.evidence:
        impact_ddq_signal = "Weak / Not Found"
    else:
        impact_ddq_signal = "Unclear"

    reasons = {
        "Entity Type": f"Public materials most clearly describe {row.entity_name} as a family office." if entity_type == "Family Office" else f"Public materials most clearly describe {row.entity_name} as a foundation or endowment." if entity_type == "Foundation / Endowment" else f"Public materials most clearly describe {row.entity_name} as an adviser or consultant." if entity_type == "Adviser / Consultant" else "Public sources do not cleanly identify the entity type.",
        "LP / Adviser Role": "Evidence indicates advisory or gatekeeper activity rather than direct LP deployment." if role == "Adviser / Gatekeeper" else "Evidence suggests direct investing or capital allocation activity." if role == "Direct LP" else "The available evidence does not resolve whether the entity is a direct LP or an adviser.",
        "Business Status": "Recent public-facing materials suggest the organization is currently operating." if business_status == "Active" else "Recent public operating evidence was not strong enough to be confident.",
        "Impact Orientation": "The sources mention impact or climate themes, but not enough to claim a core impact mandate." if impact != "Unclear" else "The sampled public sources do not clearly establish an impact orientation.",
        "Deployment Status": "The evidence suggests potential capital deployment, but it is not strong enough to claim high-confidence direct deployment." if deployment == "Possibly Deploying" else "The evidence points to advisory activity rather than direct capital deployment." if deployment == "Adviser / Non-Direct Deployer" else "Deployment status remains unclear from the sampled public evidence.",
        "Discretionary Capital Role": "The sources suggest some discretion over capital allocation." if discretionary == "Yes" else "The sources indicate advisory execution without clear discretionary control." if discretionary == "No" else "The evidence does not clearly resolve the degree of discretionary capital control.",
        "Research Relevance": "The entity appears relevant enough for shortlist review based on the available public evidence." if relevance != "Unclear" else "The available evidence is too limited to assess research relevance confidently.",
        "Fund V Fit": "The entity could merit follow-up, but the current evidence is not strong enough for a high-fit conclusion." if fit in {"Medium", "Too Early to Tell"} else "The current evidence does not support fit for the fund.",
        "LP Commitment Evidence": "The sampled evidence includes named fund-like commitments." if lp_commitment_evidence == "Named external fund commitment found" else "The sampled evidence supports general external-manager allocation but does not name specific commitments." if lp_commitment_evidence == "General external-manager allocation evidence only" else "The sampled evidence points to direct or balance-sheet investing rather than external fund commitments." if lp_commitment_evidence == "Only direct / balance-sheet investing found" else "The sampled evidence does not identify specific LP commitments.",
        "Impact DDQ Signal": "The sampled evidence suggests rigorous impact measurement or reporting expectations." if impact_ddq_signal == "Strong" else "The sampled evidence suggests some impact diligence relevance but does not prove a formal DDQ." if impact_ddq_signal == "Moderate" else "The sampled evidence does not show meaningful impact diligence expectations." if impact_ddq_signal == "Weak / Not Found" else "The sampled evidence is insufficient to assess impact diligence expectations.",
    }
    return ClassificationDecision(
        archetype=archetype,
        values={
            "Entity Type": entity_type,
            "LP / Adviser Role": role,
            "Business Status": business_status,
            "Impact Orientation": impact,
            "Deployment Status": deployment,
            "Discretionary Capital Role": discretionary,
            "Research Relevance": relevance,
            "Fund V Fit": fit,
            "Specific LP Commitments Found": specific_commitments,
            "LP Commitment Evidence": lp_commitment_evidence,
            "Impact DDQ Signal": impact_ddq_signal,
        },
        reasons=reasons,
        ai_confidence=confidence,
        selected_source_ids=[item.evidence_id for item in bundle.evidence[:4]],
        review_notes=["Mock classification path used."] if bundle.evidence else ["No evidence found."],
    )


def _mock_qa(decision: ClassificationDecision, bundle: EvidenceBundle) -> QAResult:
    issues: list[str] = []
    review_recommended = False
    adjusted = decision.ai_confidence
    if len(bundle.evidence) < 2:
        issues.append("Fewer than two evidence items were available.")
        adjusted = "Low"
        review_recommended = True
    if decision.values.get("Deployment Status") == "Possibly Deploying":
        issues.append("Deployment appears inferential rather than directly confirmed.")
        review_recommended = True
        if adjusted == "High":
            adjusted = "Medium"
    if decision.values.get("LP / Adviser Role") == "Not Clear":
        issues.append("Role classification remains unresolved.")
        review_recommended = True
    return QAResult(
        passes=not issues,
        issues=issues,
        review_recommended=review_recommended,
        adjusted_ai_confidence=adjusted,
    )
