from __future__ import annotations

import unittest
from pathlib import Path

from lp_enrichment.models import AppConfig, ClassificationDecision, EvidenceBundle, EvidenceRecord, MasterRow, PitchBookLookupResult, QAResult
from lp_enrichment.pitchbook import (
    apply_pitchbook_targeted_refresh,
    compute_priority,
    compute_uncertainty_reasons,
    map_pitchbook_entity_type,
    merge_pitchbook_evidence,
)


class PitchBookIntegrationTests(unittest.TestCase):
    def test_uncertainty_reasons_include_rule_based_triggers(self) -> None:
        row = MasterRow(row_index=0, entity_name="North Star", website="", raw={})
        bundle = EvidenceBundle(
            entity_name="North Star",
            normalized_entity_name="north-star",
            website="",
            collected_at="2026-04-06T00:00:00+00:00",
            evidence=[],
            trace={"review_reasons": ["failed_source_resolution"]},
        )
        decision = ClassificationDecision(
            archetype="other",
            values={
                "Entity Type": "Unclear",
                "LP / Adviser Role": "Not Clear",
                "Business Status": "Unclear",
                "Impact Orientation": "Unclear",
                "Deployment Status": "Unclear",
                "Discretionary Capital Role": "Unclear",
                "Research Relevance": "Medium",
                "Fund V Fit": "Too Early to Tell",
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
            ]},
            ai_confidence="Low",
            selected_source_ids=[],
            review_notes=[],
        )
        qa = QAResult(passes=False, issues=["Thin evidence"], review_recommended=True, adjusted_ai_confidence="Low")
        config = AppConfig(
            input_path=Path("in.csv"),
            output_path=Path("out.csv"),
            evidence_dir=Path("data/evidence"),
            log_dir=Path("logs"),
            metrics_path=Path("data/output/run_metrics.csv"),
        )

        reasons = compute_uncertainty_reasons(row, bundle, decision, qa, config)
        self.assertIn("no_official_website_found", reasons)
        self.assertIn("institutional_role_unclear", reasons)
        self.assertIn("failed_source_resolution", reasons)
        self.assertIn("model_uncertainty", reasons)

    def test_priority_scores_relevant_rows_and_priority_lists(self) -> None:
        row = MasterRow(
            row_index=4,
            entity_name="Aerion Capital",
            raw={"Source List": "Sponsor"},
        )
        decision = ClassificationDecision(
            archetype="institutional_lp_asset_owner",
            values={
                "Entity Type": "Unclear",
                "LP / Adviser Role": "Not Clear",
                "Business Status": "Active",
                "Impact Orientation": "Impact-Adjacent",
                "Deployment Status": "Possibly Deploying",
                "Discretionary Capital Role": "Yes",
                "Research Relevance": "High",
                "Fund V Fit": "Too Early to Tell",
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
            ]},
            ai_confidence="Medium",
            selected_source_ids=[],
            review_notes=[],
        )
        config = AppConfig(
            input_path=Path("in.csv"),
            output_path=Path("out.csv"),
            evidence_dir=Path("data/evidence"),
            log_dir=Path("logs"),
            metrics_path=Path("data/output/run_metrics.csv"),
            pitchbook_priority_source_values=["Sponsor"],
        )

        bundle = EvidenceBundle(
            entity_name="Aerion Capital",
            normalized_entity_name="aerion-capital",
            website="",
            collected_at="2026-04-06T00:00:00+00:00",
            evidence=[],
        )
        score, reasons = compute_priority(row, bundle, decision, config)
        self.assertGreaterEqual(score, 5)
        self.assertIn("research_relevance_high", reasons)
        self.assertIn("fund_v_fit_promising", reasons)
        self.assertIn("priority_source:Source List", reasons)

    def test_pitchbook_targeted_refresh_updates_identity_and_activity_only(self) -> None:
        row = MasterRow(row_index=0, entity_name="Aerion Capital", website="")
        decision = ClassificationDecision(
            archetype="institutional_lp_asset_owner",
            values={
                "Entity Type": "Other",
                "LP / Adviser Role": "Not Clear",
                "Business Status": "Probably Active",
                "Impact Orientation": "Impact-Adjacent",
                "Deployment Status": "Possibly Deploying",
                "Discretionary Capital Role": "Yes",
                "Research Relevance": "High",
                "Fund V Fit": "Too Early to Tell",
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
            ]},
            ai_confidence="Low",
            selected_source_ids=[],
            review_notes=[],
        )
        lookup = PitchBookLookupResult(
            attempted=True,
            triggered=True,
            status="success",
            lookup_success=True,
            fields={
                "display_name": "Aerion Capital",
                "entity_type": "Limited Partner",
                "institution_type": "single-family office",
                "last_direct_investment_date": "22-Dec-2025",
            },
        )

        refreshed = apply_pitchbook_targeted_refresh(row, decision, lookup)
        self.assertEqual(refreshed.values["Entity Type"], "Family Office")
        self.assertEqual(refreshed.values["LP / Adviser Role"], "Direct LP")
        self.assertEqual(refreshed.values["Deployment Status"], "High Confidence Deploying")
        self.assertEqual(refreshed.values["Business Status"], "Active")
        self.assertEqual(refreshed.values["Research Relevance"], "High")
        self.assertEqual(refreshed.values["Fund V Fit"], "Too Early to Tell")
        self.assertEqual(refreshed.ai_confidence, "Medium")

    def test_merge_pitchbook_evidence_preserves_provenance(self) -> None:
        row = MasterRow(row_index=0, entity_name="Aerion Capital")
        bundle = EvidenceBundle(
            entity_name="Aerion Capital",
            normalized_entity_name="aerion-capital",
            website="https://example.com",
            collected_at="2026-04-06T00:00:00+00:00",
            evidence=[
                EvidenceRecord(
                    evidence_id="public-1",
                    entity_name="Aerion Capital",
                    canonical_website="https://example.com",
                    source_type="website",
                    source_label="Website",
                    url="https://example.com",
                    title="Example",
                    snippet="Public evidence.",
                    collected_at="2026-04-06T00:00:00+00:00",
                )
            ],
            trace={},
        )
        lookup = PitchBookLookupResult(
            attempted=True,
            triggered=True,
            status="success",
            lookup_success=True,
            final_url="https://my.pitchbook.com/profile/674295-76/limited-partner/profile",
            run_dir="trials/authenticated_browser/output/20260407T013415Z",
            fields={
                "display_name": "Aerion Capital",
                "entity_type": "Limited Partner",
                "institution_type": "single-family office",
                "about_or_summary": "Aerion Capital is a single-family office.",
                "last_direct_investment_date": "22-Dec-2025",
            },
        )

        merged = merge_pitchbook_evidence(row, bundle, lookup)
        pitchbook_items = [item for item in merged.evidence if item.source_label == "PitchBook"]
        self.assertGreaterEqual(len(pitchbook_items), 3)
        self.assertTrue(all(item.source_reference.get("site") == "PitchBook" for item in pitchbook_items))
        self.assertEqual(merged.trace.get("canonical_display_name"), "Aerion Capital")

    def test_map_pitchbook_entity_type_prefers_institution_type(self) -> None:
        self.assertEqual(map_pitchbook_entity_type("Limited Partner", "single-family office"), "Family Office")
        self.assertEqual(map_pitchbook_entity_type("Fund Manager", ""), "GP / Fund Manager")


if __name__ == "__main__":
    unittest.main()
