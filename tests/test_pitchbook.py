from __future__ import annotations

import unittest
from pathlib import Path

from lp_enrichment.models import AppConfig, ClassificationDecision, EvidenceBundle, EvidenceRecord, MasterRow, PitchBookLookupResult, QAResult
from lp_enrichment.classification import build_output_values
from lp_enrichment.pitchbook import (
    apply_pitchbook_targeted_refresh,
    compute_priority,
    compute_uncertainty_reasons,
    map_pitchbook_entity_type,
    merge_pitchbook_evidence,
    maybe_run_pitchbook_lookup,
)


class PitchBookIntegrationTests(unittest.TestCase):
    def test_pitchbook_preflight_unavailable_skips_lookup(self) -> None:
        row = MasterRow(row_index=0, entity_name="Example LP")
        bundle = EvidenceBundle(
            entity_name="Example LP",
            normalized_entity_name="example-lp",
            website="https://example.com",
            collected_at="2026-04-29T00:00:00+00:00",
            evidence=[],
        )
        decision = ClassificationDecision(
            archetype="institutional_lp_asset_owner",
            values={
                "Entity Type": "Foundation / Endowment",
                "LP / Adviser Role": "Not Clear",
                "Business Status": "Active",
                "Impact Orientation": "Core Impact",
                "Deployment Status": "Unclear",
                "Discretionary Capital Role": "Unclear",
                "Research Relevance": "High",
                "Fund V Fit": "Medium",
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
        qa = QAResult(passes=False, issues=["Unclear"], review_recommended=True, adjusted_ai_confidence="Low")
        config = AppConfig(
            input_path=Path("in.csv"),
            output_path=Path("out.csv"),
            evidence_dir=Path("data/evidence"),
            log_dir=Path("logs"),
            metrics_path=Path("data/output/run_metrics.csv"),
            pitchbook_enabled=True,
            pitchbook_preflight_enabled=True,
            pitchbook_browser_available=False,
        )

        lookup = maybe_run_pitchbook_lookup(row, bundle, decision, qa, config)

        self.assertTrue(lookup.triggered)
        self.assertFalse(lookup.attempted)
        self.assertEqual(lookup.status, "browser_unavailable")

    def test_pitchbook_refresh_does_not_add_failure_note_when_not_attempted(self) -> None:
        decision = ClassificationDecision(
            archetype="institutional_lp_asset_owner",
            values={"Entity Type": "Foundation / Endowment"},
            reasons={"Entity Type": "Reason."},
            ai_confidence="Medium",
            selected_source_ids=[],
            review_notes=[],
        )
        lookup = PitchBookLookupResult(attempted=False, triggered=False, status="not_triggered")

        refreshed = apply_pitchbook_targeted_refresh(MasterRow(row_index=0, entity_name="Example LP"), decision, lookup)

        self.assertEqual(refreshed.review_notes, [])

    def test_empty_pitchbook_failure_note_is_not_written_to_output(self) -> None:
        row = MasterRow(row_index=0, entity_name="Example LP")
        bundle = EvidenceBundle(
            entity_name="Example LP",
            normalized_entity_name="example-lp",
            website="https://example.com",
            collected_at="2026-04-29T00:00:00+00:00",
            evidence=[
                EvidenceRecord(
                    evidence_id="1",
                    entity_name="Example LP",
                    canonical_website="https://example.com",
                    source_type="website",
                    source_label="Website",
                    url="https://example.com",
                    title="Example",
                    snippet="Example LP committed to Example Climate Fund I.",
                    collected_at="2026-04-29T00:00:00+00:00",
                )
            ],
        )
        decision = ClassificationDecision(
            archetype="institutional_lp_asset_owner",
            values={
                "Entity Type": "Foundation / Endowment",
                "LP / Adviser Role": "Probably Not Relevant",
                "Business Status": "Active",
                "Impact Orientation": "Core Impact",
                "Deployment Status": "High Confidence Deploying",
                "Discretionary Capital Role": "Yes",
                "Research Relevance": "Medium",
                "Fund V Fit": "Low",
                "Specific LP Commitments Found": "Example Climate Fund I",
                "LP Commitment Evidence": "Named external fund commitment found",
                "Impact DDQ Signal": "Moderate",
            },
            reasons={
                "Entity Type": "Reason.",
                "LP / Adviser Role": "Reason.",
                "Business Status": "Reason.",
                "Impact Orientation": "Reason.",
                "Deployment Status": "Reason.",
                "Discretionary Capital Role": "Reason.",
                "Research Relevance": "Reason.",
                "Fund V Fit": "Reason.",
                "LP Commitment Evidence": "Reason.",
                "Impact DDQ Signal": "Reason.",
            },
            ai_confidence="Medium",
            selected_source_ids=["1"],
            review_notes=["PitchBook lookup failed after trigger:"],
        )

        _, _, notes = build_output_values(
            row,
            bundle,
            decision,
            QAResult(passes=True, issues=[], review_recommended=False, adjusted_ai_confidence="Medium"),
            "data/evidence/example-lp.json",
        )

        self.assertNotIn("PitchBook lookup failed after trigger:", notes)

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
