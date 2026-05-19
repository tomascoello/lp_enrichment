from __future__ import annotations

import unittest
from pathlib import Path
from unittest.mock import patch

from lp_enrichment.io_master import SpreadsheetData
from lp_enrichment.models import AppConfig, ClassificationDecision, EnrichedRow, EvidenceBundle, EvidenceRecord, MasterRow, PitchBookLookupResult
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

    def test_run_continues_after_row_error_when_enabled(self) -> None:
        config = AppConfig(
            input_path=Path("in.csv"),
            output_path=Path("out.csv"),
            evidence_dir=Path("data/evidence"),
            log_dir=Path("logs"),
            metrics_path=Path("data/output/run_metrics.csv"),
            continue_on_error=True,
            use_mock_llm=True,
        )
        pipeline = object.__new__(EnrichmentPipeline)
        pipeline.config = config
        pipeline.runtime_filters = {}
        pipeline.spreadsheet = None
        rows = [
            MasterRow(row_index=0, entity_name="Broken Row", raw={"LP Name": "Broken Row"}),
            MasterRow(row_index=1, entity_name="Good Row", raw={"LP Name": "Good Row"}),
        ]
        spreadsheet = SpreadsheetData(path=Path("in.csv"), kind="csv", rows=rows, fieldnames=["LP Name"])
        error_row = EnrichedRow(
            row_index=0,
            values={"Entity Name": "Broken Row"},
            human_review_recommended=True,
            review_notes=["Processing failed: timeout"],
            evidence_path=Path("data/evidence/broken-row-error.json"),
        )
        good_row = EnrichedRow(
            row_index=1,
            values={"Entity Name": "Good Row"},
            human_review_recommended=False,
            review_notes=[],
            evidence_path=Path("data/evidence/good-row.json"),
        )

        with (
            patch("lp_enrichment.pipeline.load_master_spreadsheet", return_value=spreadsheet),
            patch.object(pipeline, "_preflight_pitchbook"),
            patch.object(pipeline, "process_row", side_effect=[RuntimeError("timeout"), (good_row, {"evidence": {"trace": {}}}, PitchBookLookupResult(attempted=False, triggered=False))]),
            patch.object(pipeline, "_error_result", return_value=(error_row, {"evidence": {"trace": {"stopping_reason": "error"}}}, PitchBookLookupResult(attempted=False, triggered=False, status="row_error"))),
            patch("lp_enrichment.pipeline.append_metrics_row"),
            patch("lp_enrichment.pipeline.append_pitchbook_metrics_row"),
            patch("lp_enrichment.pipeline.write_enriched_rows", return_value=Path("out.csv")),
            patch.object(pipeline, "_append_run_log"),
        ):
            summary = pipeline.run()

        self.assertEqual(summary["processed_count"], 2)
        self.assertEqual(summary["rows"], [0, 1])


if __name__ == "__main__":
    unittest.main()
