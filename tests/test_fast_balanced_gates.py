from __future__ import annotations

import unittest
from pathlib import Path

from lp_enrichment.models import AppConfig, ClassificationDecision, EvidenceBundle, EvidenceRecord
from lp_enrichment.pipeline import EnrichmentPipeline


def _pipeline(*, evidence_mode: str = "hybrid", qa_mode: str = "review_only") -> EnrichmentPipeline:
    config = AppConfig(
        input_path=Path("in.csv"),
        output_path=Path("out.csv"),
        evidence_dir=Path("data/evidence"),
        log_dir=Path("logs"),
        metrics_path=Path("data/output/run_metrics.csv"),
        evidence_mode=evidence_mode,
        qa_mode=qa_mode,
        use_mock_llm=True,
    )
    pipeline = object.__new__(EnrichmentPipeline)
    pipeline.config = config
    return pipeline


def _decision(values: dict[str, str] | None = None, confidence: str = "Medium") -> ClassificationDecision:
    base_values = {
        "Entity Type": "Foundation / Endowment",
        "LP / Adviser Role": "Direct LP",
        "Business Status": "Active",
        "Impact Orientation": "Core Impact",
        "Deployment Status": "High Confidence Deploying",
        "Discretionary Capital Role": "Yes",
        "Research Relevance": "Medium",
        "Fund V Fit": "Low",
        "Specific LP Commitments Found": "Example Climate Fund I",
        "LP Commitment Evidence": "Named external fund commitment found",
        "Impact DDQ Signal": "Moderate",
    }
    if values:
        base_values.update(values)
    return ClassificationDecision(
        archetype="institutional_lp_asset_owner",
        values=base_values,
        reasons={field: "Reason." for field in base_values if field != "Specific LP Commitments Found"},
        ai_confidence=confidence,
        selected_source_ids=["1", "2"],
        review_notes=[],
    )


def _bundle(evidence_count: int = 2) -> EvidenceBundle:
    evidence = [
        EvidenceRecord(
            evidence_id=str(index),
            entity_name="Example",
            canonical_website="https://example.com",
            source_type="website",
            source_label="Website",
            url=f"https://example.com/{index}",
            title="Example",
            snippet="Example evidence about investment activity and impact.",
            collected_at="2026-04-29T00:00:00+00:00",
        )
        for index in range(evidence_count)
    ]
    return EvidenceBundle(
        entity_name="Example",
        normalized_entity_name="example",
        website="https://example.com",
        collected_at="2026-04-29T00:00:00+00:00",
        evidence=evidence,
    )


class FastBalancedGateTests(unittest.TestCase):
    def test_review_only_qa_skips_clean_rows(self) -> None:
        pipeline = _pipeline()
        self.assertFalse(
            pipeline._should_run_model_qa(
                _decision(),
                _bundle(),
                changed_by_probe=False,
                changed_by_pitchbook=False,
            )
        )

    def test_review_only_qa_runs_for_uncertain_rows(self) -> None:
        pipeline = _pipeline()
        self.assertTrue(
            pipeline._should_run_model_qa(
                _decision({"LP / Adviser Role": "Not Clear"}),
                _bundle(),
                changed_by_probe=False,
                changed_by_pitchbook=False,
            )
        )

    def test_hybrid_agentic_escalates_relevant_unresolved_rows(self) -> None:
        pipeline = _pipeline()
        self.assertTrue(
            pipeline._should_escalate_agentic(
                _bundle(),
                _decision({"LP / Adviser Role": "Not Clear", "Research Relevance": "High"}),
            )
        )

    def test_hybrid_agentic_skips_clean_low_fit_rows(self) -> None:
        pipeline = _pipeline()
        self.assertFalse(pipeline._should_escalate_agentic(_bundle(), _decision()))


if __name__ == "__main__":
    unittest.main()
