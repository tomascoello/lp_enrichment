from __future__ import annotations

import unittest

from lp_enrichment.models import ClassificationDecision
from lp_enrichment.qa import validate_decision


class SchemaValidationTests(unittest.TestCase):
    def test_accepts_valid_enums(self) -> None:
        decision = ClassificationDecision(
            archetype="institutional_lp_asset_owner",
            values={
                "Entity Type": "Family Office",
                "LP / Adviser Role": "Direct LP",
                "Business Status": "Active",
                "Impact Orientation": "Impact-Adjacent",
                "Deployment Status": "Possibly Deploying",
                "Discretionary Capital Role": "Yes",
                "Research Relevance": "High",
                "Fund V Fit": "Medium",
                "Specific LP Commitments Found": "Example Climate Fund I",
                "LP Commitment Evidence": "Named external fund commitment found",
                "Impact DDQ Signal": "Moderate",
            },
            reasons={
                "Entity Type": "Official materials describe the entity as a family office.",
                "LP / Adviser Role": "The evidence points to direct investing activity.",
                "Business Status": "Recent public materials indicate current operations.",
                "Impact Orientation": "The sources mention climate themes without a firm core-impact mandate.",
                "Deployment Status": "The evidence suggests investing activity but not enough for high confidence.",
                "Discretionary Capital Role": "The evidence indicates control over capital allocation.",
                "Research Relevance": "The entity appears relevant for shortlist review.",
                "Fund V Fit": "The public evidence supports a medium-fit starting point.",
                "LP Commitment Evidence": "The evidence names an external fund commitment.",
                "Impact DDQ Signal": "The evidence suggests some impact diligence relevance.",
            },
            ai_confidence="Medium",
            selected_source_ids=["1"],
            review_notes=[],
        )

        self.assertEqual(validate_decision(decision), [])

    def test_rejects_invalid_enum(self) -> None:
        decision = ClassificationDecision(
            archetype="other",
            values={
                "Entity Type": "Bank",
                "LP / Adviser Role": "Direct LP",
                "Business Status": "Active",
                "Impact Orientation": "Impact-Adjacent",
                "Deployment Status": "Possibly Deploying",
                "Discretionary Capital Role": "Yes",
                "Research Relevance": "High",
                "Fund V Fit": "Medium",
                "Specific LP Commitments Found": "Example Climate Fund I",
                "LP Commitment Evidence": "Invalid evidence",
                "Impact DDQ Signal": "Moderate",
            },
            reasons={field: "Reason." for field in [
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
            ]},
            ai_confidence="Medium",
            selected_source_ids=["1"],
            review_notes=[],
        )

        issues = validate_decision(decision)
        self.assertEqual(len(issues), 2)
        self.assertIn("Invalid value for Entity Type", issues[0])
        self.assertIn("Invalid value for LP Commitment Evidence", issues[1])


if __name__ == "__main__":
    unittest.main()
