from __future__ import annotations

import unittest

from lp_enrichment.classification import build_output_values
from lp_enrichment.llm import _mock_classification, _parse_classification_payload
from lp_enrichment.models import ClassificationDecision, EvidenceBundle, EvidenceRecord, MasterRow, QAResult


def _bundle(snippet: str) -> EvidenceBundle:
    return EvidenceBundle(
        entity_name="Example LP",
        normalized_entity_name="example-lp",
        website="https://example.com",
        collected_at="2026-04-28T00:00:00+00:00",
        evidence=[
            EvidenceRecord(
                evidence_id="1",
                entity_name="Example LP",
                canonical_website="https://example.com",
                source_type="website",
                source_label="Website",
                url="https://example.com/investments",
                title="Investments",
                snippet=snippet,
                collected_at="2026-04-28T00:00:00+00:00",
                relevant_fields=["LP / Adviser Role", "Fund V Fit"],
                evidence_summary=snippet,
                raw_excerpt=snippet,
            )
        ],
    )


def _decision(values: dict[str, str] | None = None) -> ClassificationDecision:
    base_values = {
        "Entity Type": "Foundation / Endowment",
        "LP / Adviser Role": "Not Clear",
        "Business Status": "Active",
        "Impact Orientation": "Core Impact",
        "Deployment Status": "Unclear",
        "Discretionary Capital Role": "Unclear",
        "Research Relevance": "High",
        "Fund V Fit": "Too Early to Tell",
        "Specific LP Commitments Found": "None found",
        "LP Commitment Evidence": "No specific commitment found",
        "Impact DDQ Signal": "Moderate",
    }
    if values:
        base_values.update(values)
    reasons = {
        field: "Reason."
        for field in [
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
        ]
    }
    return ClassificationDecision(
        archetype="institutional_lp_asset_owner",
        values=base_values,
        reasons=reasons,
        ai_confidence="Medium",
        selected_source_ids=["1"],
        review_notes=[],
    )


class CommitmentFieldTests(unittest.TestCase):
    def test_parse_classification_payload_includes_commitment_fields(self) -> None:
        payload = {
            "entity_type": {"value": "Foundation / Endowment", "reason": "Reason."},
            "lp_adviser_role": {"value": "Direct LP", "reason": "Reason."},
            "business_status": {"value": "Active", "reason": "Reason."},
            "impact_orientation": {"value": "Core Impact", "reason": "Reason."},
            "deployment_status": {"value": "High Confidence Deploying", "reason": "Reason."},
            "discretionary_capital_role": {"value": "Yes", "reason": "Reason."},
            "research_relevance": {"value": "High", "reason": "Reason."},
            "fund_v_fit": {"value": "High", "reason": "Reason."},
            "specific_lp_commitments_found": "Example Climate Fund I; Example Inclusion Fund II",
            "lp_commitment_evidence": {"value": "Named external fund commitment found", "reason": "Reason."},
            "impact_ddq_signal": {"value": "Strong", "reason": "Reason."},
            "ai_confidence": "High",
            "archetype": "institutional_lp_asset_owner",
            "review_notes": [],
            "selected_source_ids": ["1"],
        }

        decision = _parse_classification_payload(payload)

        self.assertEqual(decision.values["Specific LP Commitments Found"], "Example Climate Fund I; Example Inclusion Fund II")
        self.assertEqual(decision.values["LP Commitment Evidence"], "Named external fund commitment found")
        self.assertEqual(decision.values["Impact DDQ Signal"], "Strong")

    def test_mock_classification_includes_commitment_fields(self) -> None:
        decision = _mock_classification(
            MasterRow(row_index=0, entity_name="Example LP", website="https://example.com"),
            _bundle("Example LP is a foundation with impact measurement and investments in funds."),
        )

        self.assertIn("Specific LP Commitments Found", decision.values)
        self.assertIn("LP Commitment Evidence", decision.values)
        self.assertIn("Impact DDQ Signal", decision.values)

    def test_blank_specific_commitments_defaults_to_none_found(self) -> None:
        output, _, _ = build_output_values(
            MasterRow(row_index=0, entity_name="Example LP", website="https://example.com"),
            _bundle("Example LP has impact investing activity."),
            _decision({"Specific LP Commitments Found": ""}),
            QAResult(passes=True, issues=[], review_recommended=False, adjusted_ai_confidence="Medium"),
            "data/evidence/example-lp.json",
        )

        self.assertEqual(output["Specific LP Commitments Found"], "None found")

    def test_direct_lp_without_commitment_evidence_triggers_review(self) -> None:
        output, review, notes = build_output_values(
            MasterRow(row_index=0, entity_name="Example LP", website="https://example.com"),
            _bundle("Example LP is a limited partner that invests through funds."),
            _decision(
                {
                    "LP / Adviser Role": "Direct LP",
                    "LP Commitment Evidence": "No specific commitment found",
                    "Specific LP Commitments Found": "None found",
                }
            ),
            QAResult(passes=True, issues=[], review_recommended=False, adjusted_ai_confidence="Medium"),
            "data/evidence/example-lp.json",
        )

        self.assertEqual(output["LP / Adviser Role"], "Direct LP")
        self.assertTrue(review)
        self.assertIn("Direct LP classification lacks named commitment or external-manager allocation evidence.", notes)

    def test_final_review_notes_drop_stale_no_commitment_note(self) -> None:
        decision = _decision(
            {
                "LP / Adviser Role": "Probably Not Relevant",
                "Specific LP Commitments Found": "Example Climate Fund I",
                "LP Commitment Evidence": "Named external fund commitment found",
                "Fund V Fit": "Low",
            }
        )
        decision.reasons["LP / Adviser Role"] = "Public evidence focuses on grantmaking without explicit mention of allocating capital into external managers."
        decision.reasons["Fund V Fit"] = "Example LP does not show clear evidence of being an LP or gatekeeper allocating to external funds."
        decision.review_notes.append("No explicit evidence found of external fund commitments or advisory roles to other capital owners.")
        decision.review_notes.append("Entity is primarily deploying its own capital rather than allocating to external fund managers.")
        decision.review_notes.append("Impact orientation is clear and core to its mission.")
        decision.review_notes.append("Deployment through grantmaking and social investing is well documented.")

        output, _, notes = build_output_values(
            MasterRow(row_index=0, entity_name="Example LP", website="https://example.com"),
            _bundle("Example LP committed to Example Climate Fund I."),
            decision,
            QAResult(passes=True, issues=[], review_recommended=False, adjusted_ai_confidence="Medium"),
            "data/evidence/example-lp.json",
        )

        self.assertNotIn("No explicit evidence found of external fund commitments or advisory roles to other capital owners.", notes)
        self.assertNotIn("Entity is primarily deploying its own capital rather than allocating to external fund managers.", notes)
        self.assertNotIn("Impact orientation is clear and core to its mission.", notes)
        self.assertNotIn("Deployment through grantmaking and social investing is well documented.", notes)
        self.assertIn("Named external fund commitments were found", output["Key Evidence / Rationale"])
        self.assertIn("Named commitments were found", output["Key Evidence / Rationale"])


if __name__ == "__main__":
    unittest.main()
