from __future__ import annotations

import unittest

from lp_enrichment.classification import apply_post_classification_rules
from lp_enrichment.models import ClassificationDecision, EvidenceBundle, EvidenceRecord


class ClassificationPostprocessTests(unittest.TestCase):
    def test_direct_lp_downgrades_without_explicit_lp_allocation_evidence(self) -> None:
        bundle = EvidenceBundle(
            entity_name="Example Ventures",
            normalized_entity_name="example-ventures",
            website="https://example.com",
            collected_at="2026-04-03T00:00:00+00:00",
            evidence=[
                EvidenceRecord(
                    evidence_id="1",
                    entity_name="Example Ventures",
                    canonical_website="https://example.com",
                    source_type="website",
                    source_label="Website",
                    url="https://example.com/portfolio",
                    title="Portfolio",
                    snippet="Example Ventures backs startups and highlights portfolio companies.",
                    collected_at="2026-04-03T00:00:00+00:00",
                    relevant_fields=["LP / Adviser Role"],
                    evidence_summary="Backs startups and shows portfolio companies.",
                    raw_excerpt="Example Ventures backs startups and highlights portfolio companies.",
                )
            ],
        )
        decision = ClassificationDecision(
            archetype="gp_fund_manager",
            values={
                "Entity Type": "Fund of Funds / Multi-Manager",
                "LP / Adviser Role": "Direct LP",
                "Business Status": "Active",
                "Impact Orientation": "Unclear",
                "Deployment Status": "Possibly Deploying",
                "Discretionary Capital Role": "Yes",
                "Research Relevance": "High",
                "Fund V Fit": "High",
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
            selected_source_ids=["1"],
            review_notes=[],
        )

        adjusted, resolved_website = apply_post_classification_rules(
            type("Row", (), {"website": "https://example.com"})(),
            decision,
            bundle,
        )
        self.assertEqual(adjusted.values["Entity Type"], "GP / Fund Manager")
        self.assertEqual(adjusted.values["LP / Adviser Role"], "Probably Not Relevant")
        self.assertEqual(adjusted.values["Fund V Fit"], "Low")
        self.assertEqual(resolved_website, "https://example.com/portfolio")

    def test_both_requires_two_distinct_supporting_urls(self) -> None:
        bundle = EvidenceBundle(
            entity_name="Allocator Advisory",
            normalized_entity_name="allocator-advisory",
            website="https://allocator.example",
            collected_at="2026-04-03T00:00:00+00:00",
            evidence=[
                EvidenceRecord(
                    evidence_id="1",
                    entity_name="Allocator Advisory",
                    canonical_website="https://allocator.example",
                    source_type="website",
                    source_label="Website",
                    url="https://allocator.example/services",
                    title="Services",
                    snippet="Allocator Advisory supports manager selection for clients.",
                    collected_at="2026-04-03T00:00:00+00:00",
                    relevant_fields=["LP / Adviser Role"],
                    evidence_summary="Supports manager selection for clients.",
                    raw_excerpt="Allocator Advisory supports manager selection for clients.",
                )
            ],
        )
        decision = ClassificationDecision(
            archetype="adviser_gatekeeper",
            values={
                "Entity Type": "Adviser / Consultant",
                "LP / Adviser Role": "Both",
                "Business Status": "Active",
                "Impact Orientation": "Unclear",
                "Deployment Status": "Adviser / Non-Direct Deployer",
                "Discretionary Capital Role": "No",
                "Research Relevance": "Medium",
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
            ai_confidence="Medium",
            selected_source_ids=["1"],
            review_notes=[],
        )

        adjusted, _ = apply_post_classification_rules(
            type("Row", (), {"website": "https://allocator.example"})(),
            decision,
            bundle,
        )
        self.assertEqual(adjusted.values["LP / Adviser Role"], "Not Clear")

    def test_more_relevant_operating_website_wins_output_website(self) -> None:
        bundle = EvidenceBundle(
            entity_name="31 Ventures",
            normalized_entity_name="31-ventures",
            website="https://mitsui-fudosan.co.jp",
            collected_at="2026-04-03T00:00:00+00:00",
            evidence=[
                EvidenceRecord(
                    evidence_id="1",
                    entity_name="31 Ventures",
                    canonical_website="https://mitsui-fudosan.co.jp",
                    source_type="website",
                    source_label="Website",
                    url="https://31ventures.jp/portfolio",
                    title="31 Ventures Portfolio",
                    snippet="31 Ventures portfolio companies and operated venture activities.",
                    collected_at="2026-04-03T00:00:00+00:00",
                    relevant_fields=["Entity Type", "LP / Adviser Role", "Fund V Fit"],
                    evidence_summary="31 Ventures shows portfolio companies and direct venture activity.",
                    raw_excerpt="31 Ventures portfolio companies and operated venture activities.",
                )
            ],
        )
        decision = ClassificationDecision(
            archetype="gp_fund_manager",
            values={
                "Entity Type": "GP / Fund Manager",
                "LP / Adviser Role": "Not Clear",
                "Business Status": "Active",
                "Impact Orientation": "Unclear",
                "Deployment Status": "Possibly Deploying",
                "Discretionary Capital Role": "Yes",
                "Research Relevance": "High",
                "Fund V Fit": "Low",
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
            selected_source_ids=["1"],
            review_notes=[],
        )

        adjusted, resolved_website = apply_post_classification_rules(
            type("Row", (), {"website": "https://mitsui-fudosan.co.jp"})(),
            decision,
            bundle,
        )
        self.assertEqual(resolved_website, "https://31ventures.jp/portfolio")
        self.assertEqual(adjusted.values["Entity Type"], "GP / Fund Manager")

    def test_operated_funds_and_portfolio_block_fund_of_funds(self) -> None:
        bundle = EvidenceBundle(
            entity_name="Example CVC",
            normalized_entity_name="example-cvc",
            website="https://parent.example",
            collected_at="2026-04-03T00:00:00+00:00",
            evidence=[
                EvidenceRecord(
                    evidence_id="1",
                    entity_name="Example CVC",
                    canonical_website="https://parent.example",
                    source_type="website",
                    source_label="Website",
                    url="https://examplecvc.example/fund",
                    title="Example CVC Fund",
                    snippet="Example CVC operates a venture fund and highlights portfolio companies.",
                    collected_at="2026-04-03T00:00:00+00:00",
                    relevant_fields=["Entity Type", "Deployment Status"],
                    evidence_summary="Operates a venture fund and shows direct portfolio activity.",
                    raw_excerpt="Example CVC operates a venture fund and highlights portfolio companies.",
                )
            ],
        )
        decision = ClassificationDecision(
            archetype="strategic_corporate_investor_cvc",
            values={
                "Entity Type": "Fund of Funds / Multi-Manager",
                "LP / Adviser Role": "Not Clear",
                "Business Status": "Active",
                "Impact Orientation": "Unclear",
                "Deployment Status": "Possibly Deploying",
                "Discretionary Capital Role": "Yes",
                "Research Relevance": "High",
                "Fund V Fit": "Low",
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
            selected_source_ids=["1"],
            review_notes=[],
        )

        adjusted, _ = apply_post_classification_rules(
            type("Row", (), {"website": "https://parent.example"})(),
            decision,
            bundle,
        )
        self.assertEqual(adjusted.values["Entity Type"], "GP / Fund Manager")

    def test_confidence_downgrades_when_taxonomy_reconciliation_needed(self) -> None:
        bundle = EvidenceBundle(
            entity_name="Example Ventures",
            normalized_entity_name="example-ventures",
            website="https://parent.example",
            collected_at="2026-04-03T00:00:00+00:00",
            evidence=[
                EvidenceRecord(
                    evidence_id="1",
                    entity_name="Example Ventures",
                    canonical_website="https://parent.example",
                    source_type="website",
                    source_label="Website",
                    url="https://exampleventures.example/portfolio",
                    title="Portfolio",
                    snippet="Example Ventures portfolio companies and venture fund activity.",
                    collected_at="2026-04-03T00:00:00+00:00",
                    relevant_fields=["Entity Type", "Fund V Fit"],
                    evidence_summary="Operated venture vehicle with portfolio companies.",
                    raw_excerpt="Example Ventures portfolio companies and venture fund activity.",
                )
            ],
        )
        decision = ClassificationDecision(
            archetype="gp_fund_manager",
            values={
                "Entity Type": "Fund of Funds / Multi-Manager",
                "LP / Adviser Role": "Not Clear",
                "Business Status": "Active",
                "Impact Orientation": "Unclear",
                "Deployment Status": "Possibly Deploying",
                "Discretionary Capital Role": "Yes",
                "Research Relevance": "High",
                "Fund V Fit": "Low",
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
            ai_confidence="High",
            selected_source_ids=["1"],
            review_notes=[],
        )

        adjusted, _ = apply_post_classification_rules(
            type("Row", (), {"website": "https://parent.example"})(),
            decision,
            bundle,
        )
        self.assertEqual(adjusted.ai_confidence, "Medium")

    def test_explicit_official_family_office_identification_overrides_other(self) -> None:
        bundle = EvidenceBundle(
            entity_name="North Star",
            normalized_entity_name="north-star",
            website="https://northstar.example",
            collected_at="2026-04-03T00:00:00+00:00",
            evidence=[
                EvidenceRecord(
                    evidence_id="1",
                    entity_name="North Star",
                    canonical_website="https://northstar.example",
                    source_type="website",
                    source_label="Website",
                    url="https://northstar.example/about",
                    title="About",
                    snippet="North Star is a single-family office focused on long-term capital stewardship.",
                    collected_at="2026-04-03T00:00:00+00:00",
                    relevant_fields=["Entity Type"],
                    evidence_summary="Official site describes the entity as a single-family office.",
                    raw_excerpt="North Star is a single-family office focused on long-term capital stewardship.",
                )
            ],
        )
        decision = ClassificationDecision(
            archetype="institutional_lp_asset_owner",
            values={
                "Entity Type": "Other",
                "LP / Adviser Role": "Not Clear",
                "Business Status": "Active",
                "Impact Orientation": "Unclear",
                "Deployment Status": "Possibly Deploying",
                "Discretionary Capital Role": "Yes",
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
            ai_confidence="Medium",
            selected_source_ids=["1"],
            review_notes=[],
        )

        adjusted, _ = apply_post_classification_rules(
            type("Row", (), {"website": "https://northstar.example"})(),
            decision,
            bundle,
        )
        self.assertEqual(adjusted.values["Entity Type"], "Family Office")

    def test_gp_like_actor_prefers_probably_not_relevant_role(self) -> None:
        bundle = EvidenceBundle(
            entity_name="Example Ventures",
            normalized_entity_name="example-ventures",
            website="https://exampleventures.example",
            collected_at="2026-04-03T00:00:00+00:00",
            evidence=[
                EvidenceRecord(
                    evidence_id="1",
                    entity_name="Example Ventures",
                    canonical_website="https://exampleventures.example",
                    source_type="website",
                    source_label="Website",
                    url="https://exampleventures.example/portfolio",
                    title="Portfolio",
                    snippet="Example Ventures operates a venture fund and highlights portfolio companies.",
                    collected_at="2026-04-03T00:00:00+00:00",
                    relevant_fields=["Entity Type", "LP / Adviser Role", "Research Relevance", "Fund V Fit"],
                    evidence_summary="Operated venture fund with direct portfolio activity.",
                    raw_excerpt="Example Ventures operates a venture fund and highlights portfolio companies.",
                )
            ],
        )
        decision = ClassificationDecision(
            archetype="gp_fund_manager",
            values={
                "Entity Type": "GP / Fund Manager",
                "LP / Adviser Role": "Not Clear",
                "Business Status": "Active",
                "Impact Orientation": "Unclear",
                "Deployment Status": "Possibly Deploying",
                "Discretionary Capital Role": "Yes",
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
            ai_confidence="Medium",
            selected_source_ids=["1"],
            review_notes=[],
        )

        adjusted, _ = apply_post_classification_rules(
            type("Row", (), {"website": "https://exampleventures.example"})(),
            decision,
            bundle,
        )
        self.assertEqual(adjusted.values["LP / Adviser Role"], "Probably Not Relevant")
        self.assertEqual(adjusted.values["Fund V Fit"], "Low")
        self.assertEqual(adjusted.values["Research Relevance"], "High")

    def test_obvious_website_reconciliation_does_not_downgrade_high_confidence(self) -> None:
        bundle = EvidenceBundle(
            entity_name="31 Ventures",
            normalized_entity_name="31-ventures",
            website="https://mitsui-fudosan.co.jp",
            collected_at="2026-04-03T00:00:00+00:00",
            evidence=[
                EvidenceRecord(
                    evidence_id="1",
                    entity_name="31 Ventures",
                    canonical_website="https://mitsui-fudosan.co.jp",
                    source_type="website",
                    source_label="Website",
                    url="https://31ventures.jp/portfolio",
                    title="31 Ventures Portfolio",
                    snippet="31 Ventures portfolio companies and venture fund activity.",
                    collected_at="2026-04-03T00:00:00+00:00",
                    relevant_fields=["Entity Type", "LP / Adviser Role", "Fund V Fit"],
                    evidence_summary="31 Ventures shows direct venture activity and portfolio companies.",
                    raw_excerpt="31 Ventures portfolio companies and venture fund activity.",
                )
            ],
        )
        decision = ClassificationDecision(
            archetype="gp_fund_manager",
            values={
                "Entity Type": "GP / Fund Manager",
                "LP / Adviser Role": "Probably Not Relevant",
                "Business Status": "Active",
                "Impact Orientation": "Unclear",
                "Deployment Status": "High Confidence Deploying",
                "Discretionary Capital Role": "Yes",
                "Research Relevance": "High",
                "Fund V Fit": "Low",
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
            ai_confidence="High",
            selected_source_ids=["1"],
            review_notes=[],
        )

        adjusted, resolved_website = apply_post_classification_rules(
            type("Row", (), {"website": "https://mitsui-fudosan.co.jp"})(),
            decision,
            bundle,
        )
        self.assertEqual(resolved_website, "https://31ventures.jp/portfolio")
        self.assertEqual(adjusted.ai_confidence, "High")

    def test_explicit_official_external_manager_language_supports_direct_lp(self) -> None:
        bundle = EvidenceBundle(
            entity_name="Allocator Example",
            normalized_entity_name="allocator-example",
            website="https://allocator.example",
            collected_at="2026-04-03T00:00:00+00:00",
            evidence=[
                EvidenceRecord(
                    evidence_id="1",
                    entity_name="Allocator Example",
                    canonical_website="https://allocator.example",
                    source_type="website",
                    source_label="Website",
                    url="https://allocator.example/approach",
                    title="Investment Approach",
                    snippet="We invest through external managers and private funds across our alternatives program.",
                    collected_at="2026-04-03T00:00:00+00:00",
                    relevant_fields=["LP / Adviser Role"],
                    evidence_summary="Official site says the entity invests through external managers and private funds.",
                    raw_excerpt="We invest through external managers and private funds across our alternatives program.",
                )
            ],
        )
        decision = ClassificationDecision(
            archetype="institutional_lp_asset_owner",
            values={
                "Entity Type": "Asset Owner",
                "LP / Adviser Role": "Not Clear",
                "Business Status": "Active",
                "Impact Orientation": "Unclear",
                "Deployment Status": "Possibly Deploying",
                "Discretionary Capital Role": "Yes",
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
            ai_confidence="Medium",
            selected_source_ids=["1"],
            review_notes=[],
        )

        adjusted, _ = apply_post_classification_rules(
            type("Row", (), {"website": "https://allocator.example"})(),
            decision,
            bundle,
        )
        self.assertEqual(adjusted.values["LP / Adviser Role"], "Direct LP")

    def test_explicit_official_direct_investing_language_supports_high_confidence_deploying(self) -> None:
        bundle = EvidenceBundle(
            entity_name="Fund Manager Example",
            normalized_entity_name="fund-manager-example",
            website="https://fundmanager.example",
            collected_at="2026-04-03T00:00:00+00:00",
            evidence=[
                EvidenceRecord(
                    evidence_id="1",
                    entity_name="Fund Manager Example",
                    canonical_website="https://fundmanager.example",
                    source_type="website",
                    source_label="Website",
                    url="https://fundmanager.example/fund",
                    title="Our Fund",
                    snippet="We operate a venture fund, allocate capital to startups, and support portfolio companies after investment.",
                    collected_at="2026-04-03T00:00:00+00:00",
                    relevant_fields=["Deployment Status", "Entity Type"],
                    evidence_summary="Official site explicitly describes fund operation, capital allocation, and portfolio activity.",
                    raw_excerpt="We operate a venture fund, allocate capital to startups, and support portfolio companies after investment.",
                )
            ],
        )
        decision = ClassificationDecision(
            archetype="gp_fund_manager",
            values={
                "Entity Type": "GP / Fund Manager",
                "LP / Adviser Role": "Probably Not Relevant",
                "Business Status": "Active",
                "Impact Orientation": "Unclear",
                "Deployment Status": "Possibly Deploying",
                "Discretionary Capital Role": "Yes",
                "Research Relevance": "High",
                "Fund V Fit": "Low",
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
            selected_source_ids=["1"],
            review_notes=[],
        )

        adjusted, _ = apply_post_classification_rules(
            type("Row", (), {"website": "https://fundmanager.example"})(),
            decision,
            bundle,
        )
        self.assertEqual(adjusted.values["Deployment Status"], "High Confidence Deploying")

    def test_explicit_official_insurer_identification_overrides_other(self) -> None:
        bundle = EvidenceBundle(
            entity_name="Insurance Example",
            normalized_entity_name="insurance-example",
            website="https://insurance.example",
            collected_at="2026-04-03T00:00:00+00:00",
            evidence=[
                EvidenceRecord(
                    evidence_id="1",
                    entity_name="Insurance Example",
                    canonical_website="https://insurance.example",
                    source_type="website",
                    source_label="Website",
                    url="https://insurance.example/about",
                    title="About",
                    snippet="Insurance Example is a global insurance company and balance-sheet investor.",
                    collected_at="2026-04-03T00:00:00+00:00",
                    relevant_fields=["Entity Type"],
                    evidence_summary="Official site explicitly identifies the entity as an insurance company.",
                    raw_excerpt="Insurance Example is a global insurance company and balance-sheet investor.",
                )
            ],
        )
        decision = ClassificationDecision(
            archetype="institutional_lp_asset_owner",
            values={
                "Entity Type": "Other",
                "LP / Adviser Role": "Probably Not Relevant",
                "Business Status": "Active",
                "Impact Orientation": "Unclear",
                "Deployment Status": "Possibly Deploying",
                "Discretionary Capital Role": "Yes",
                "Research Relevance": "Medium",
                "Fund V Fit": "Low",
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
            selected_source_ids=["1"],
            review_notes=[],
        )

        adjusted, _ = apply_post_classification_rules(
            type("Row", (), {"website": "https://insurance.example"})(),
            decision,
            bundle,
        )
        self.assertEqual(adjusted.values["Entity Type"], "Insurance")


if __name__ == "__main__":
    unittest.main()
