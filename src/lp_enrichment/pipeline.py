from __future__ import annotations

import json
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

from .classification import build_output_values
from .commitment_probe import CommitmentProbe
from .evidence_pipeline import EvidenceCollector
from .evidence_store import save_evidence_bundle
from .io_master import SpreadsheetData, load_master_spreadsheet, write_enriched_rows
from .llm import ResponsesClient
from .metrics import RowMetricsTracker, append_metrics_row, append_pitchbook_metrics_row
from .models import EnrichedRow, EvidenceBundle, MasterRow, ClassificationDecision, QAResult, PitchBookLookupResult
from .pitchbook import apply_pitchbook_targeted_refresh, merge_pitchbook_evidence, maybe_run_pitchbook_lookup, pitchbook_browser_is_available
from .utils import ensure_parent, slugify


class EnrichmentPipeline:
    """Row-wise LP enrichment pipeline."""

    def __init__(self, config, runtime_filters: dict[str, object]) -> None:
        self.config = config
        self.runtime_filters = runtime_filters
        self.spreadsheet: SpreadsheetData | None = None
        self.evidence_collector = EvidenceCollector(config)
        self.commitment_probe = CommitmentProbe(config)
        self.llm = ResponsesClient(
            model=self.config.model,
            qa_model=self.config.qa_model,
            use_mock=self.config.use_mock_llm,
        )

    @property
    def llm_mode(self) -> str:
        return "mock" if self.llm.use_mock else "openai"

    def run(self) -> dict[str, object]:
        self.spreadsheet = load_master_spreadsheet(self.config.input_path, self.config.worksheet_name)
        self._preflight_pitchbook()
        target_rows = self._select_rows(self.spreadsheet.rows)
        if not target_rows:
            raise ValueError("No matching rows were found for the requested filters.")
        enriched_rows: list[EnrichedRow] = []
        debug_records: list[dict[str, object]] = []
        total_rows = len(target_rows)
        for position, row in enumerate(target_rows, start=1):
            print(f"[{position}/{total_rows}] Processing: {row.entity_name}")
            tracker = RowMetricsTracker(self.config, row)
            try:
                result, debug_payload, pitchbook_lookup = self.process_row(row, tracker)
            except Exception as exc:
                error_message = str(exc)
                append_metrics_row(
                    self.config.metrics_path,
                    tracker.finish(
                        stopping_reason="error",
                        fetched_page_count=0,
                        search_rounds=0,
                        success=False,
                        human_review_recommended=None,
                        notes_or_errors=error_message,
                    ),
                )
                if not self.config.continue_on_error:
                    raise
                print(f"Row failed but continue_on_error is enabled: {row.entity_name}: {error_message}")
                result, debug_payload, pitchbook_lookup = self._error_result(row, error_message)
            enriched_rows.append(result)
            debug_records.append(debug_payload)
            append_pitchbook_metrics_row(
                self.config.pitchbook_metrics_path,
                self._pitchbook_metrics_row(row, pitchbook_lookup, result.human_review_recommended),
            )
            trace = debug_payload["evidence"].get("trace", {})
            append_metrics_row(
                self.config.metrics_path,
                tracker.finish(
                    stopping_reason=str(trace.get("stopping_reason", "")),
                    fetched_page_count=int(trace.get("fetched_page_count", 0) or 0),
                    search_rounds=int(trace.get("search_rounds", 0) or 0),
                    success=True,
                    human_review_recommended=result.human_review_recommended,
                    notes_or_errors=" | ".join(result.review_notes),
                ),
            )

        output_path: Path | None = None
        if not self.config.dry_run:
            output_path = write_enriched_rows(
                self.spreadsheet,
                enriched_rows,
                output_path=self.config.output_path,
                worksheet_name=self.config.worksheet_name,
            )

        if self.config.debug_dir:
            self._write_debug_payload(debug_records)

        summary = {
            "processed_count": len(enriched_rows),
            "dry_run": self.config.dry_run,
            "output_path": str(output_path) if output_path else None,
            "rows": [item.row_index for item in enriched_rows],
        }
        self._append_run_log(summary)
        return summary

    def collect_evidence_only(self) -> dict[str, object]:
        self.spreadsheet = load_master_spreadsheet(self.config.input_path, self.config.worksheet_name)
        target_rows = self._select_rows(self.spreadsheet.rows)
        if not target_rows:
            raise ValueError("No matching rows were found for the requested filters.")
        bundles = []
        total_rows = len(target_rows)
        for position, row in enumerate(target_rows, start=1):
            print(f"[{position}/{total_rows}] Collecting evidence: {row.entity_name}")
            tracker = RowMetricsTracker(self.config, row)
            try:
                bundle = self.evidence_collector.collect(row, metrics_tracker=tracker)
            except Exception as exc:
                error_message = str(exc)
                append_metrics_row(
                    self.config.metrics_path,
                    tracker.finish(
                        stopping_reason="error",
                        fetched_page_count=0,
                        search_rounds=0,
                        success=False,
                        human_review_recommended=None,
                        notes_or_errors=error_message,
                    ),
                )
                if not self.config.continue_on_error:
                    raise
                print(f"Evidence collection failed but continue_on_error is enabled: {row.entity_name}: {error_message}")
                continue
            bundles.append(bundle)
            trace = bundle.trace or {}
            append_metrics_row(
                self.config.metrics_path,
                tracker.finish(
                    stopping_reason=str(trace.get("stopping_reason", "")),
                    fetched_page_count=int(trace.get("fetched_page_count", 0) or 0),
                    search_rounds=int(trace.get("search_rounds", 0) or 0),
                    success=True,
                    human_review_recommended=None,
                    notes_or_errors=" | ".join(bundle.warnings),
                ),
            )
        summary = {
            "processed_count": len(bundles),
            "dry_run": True,
            "output_path": None,
            "rows": [row.row_index for row in target_rows],
            "evidence_files": [
                str(Path(self.config.evidence_dir) / f"{bundle.normalized_entity_name}.json")
                for bundle in bundles
            ],
        }
        self._append_run_log(summary)
        return summary

    def process_row(
        self,
        row: MasterRow,
        metrics_tracker: RowMetricsTracker | None = None,
    ) -> tuple[EnrichedRow, dict[str, object], object]:
        bundle = self.evidence_collector.collect(row, metrics_tracker=metrics_tracker)
        evidence_path = Path(self.config.evidence_dir) / f"{bundle.normalized_entity_name}.json"

        preliminary_decision = self.llm.classify(row, bundle, metrics_tracker=metrics_tracker)
        bundle, preliminary_decision, commitment_probe_added = self._apply_commitment_probe(
            row,
            bundle,
            preliminary_decision,
            evidence_path,
            metrics_tracker,
        )
        if self._should_escalate_agentic(bundle, preliminary_decision):
            bundle = self.evidence_collector.collect_agentic(row, metrics_tracker=metrics_tracker, ignore_cache=True)
            evidence_path = Path(self.config.evidence_dir) / f"{bundle.normalized_entity_name}.json"
            bundle.trace["hybrid_agentic_escalation"] = True
            preliminary_decision = self.llm.classify(row, bundle, metrics_tracker=metrics_tracker)
            bundle, preliminary_decision, escalated_probe_added = self._apply_commitment_probe(
                row,
                bundle,
                preliminary_decision,
                evidence_path,
                metrics_tracker,
            )
            commitment_probe_added = commitment_probe_added or escalated_probe_added
        preliminary_qa = self._qa_or_skip(row, bundle, preliminary_decision, metrics_tracker, changed_by_probe=commitment_probe_added)
        pitchbook_lookup = maybe_run_pitchbook_lookup(row, bundle, preliminary_decision, preliminary_qa, self.config)
        bundle = merge_pitchbook_evidence(row, bundle, pitchbook_lookup)
        if pitchbook_lookup.attempted:
            save_evidence_bundle(
                evidence_path,
                row,
                bundle.evidence,
                canonical_website=bundle.website,
                resolved_via=bundle.resolved_via,
                warnings=bundle.warnings,
                trace=bundle.trace,
            )
        decision = apply_pitchbook_targeted_refresh(row, preliminary_decision, pitchbook_lookup)
        qa_result = (
            self.llm.qa(row, bundle, decision, metrics_tracker=metrics_tracker)
            if pitchbook_lookup.classification_changed and self._should_run_model_qa(decision, bundle, changed_by_probe=False, changed_by_pitchbook=True)
            else preliminary_qa
        )
        output_values, review_recommended, review_notes = build_output_values(
            row,
            bundle,
            decision,
            qa_result,
            str(evidence_path),
        )
        output_values["Processed At"] = datetime.now(timezone.utc).isoformat()
        output_values["Human Review Recommended"] = "TRUE" if review_recommended else "FALSE"
        output_values["Review Notes"] = " | ".join(review_notes)

        enriched = EnrichedRow(
            row_index=row.row_index,
            values=output_values,
            human_review_recommended=review_recommended,
            review_notes=review_notes,
            evidence_path=evidence_path,
        )
        debug_payload = {
            "row_index": row.row_index,
            "entity_name": row.entity_name,
            "preliminary_decision": {
                "values": preliminary_decision.values,
                "reasons": preliminary_decision.reasons,
                "ai_confidence": preliminary_decision.ai_confidence,
                "selected_source_ids": preliminary_decision.selected_source_ids,
                "review_notes": preliminary_decision.review_notes,
            },
            "decision": {
                "values": decision.values,
                "reasons": decision.reasons,
                "ai_confidence": decision.ai_confidence,
                "selected_source_ids": decision.selected_source_ids,
                "review_notes": decision.review_notes,
            },
            "preliminary_qa_result": asdict(preliminary_qa),
            "qa_result": asdict(qa_result),
            "pitchbook_lookup": asdict(pitchbook_lookup),
            "evidence": bundle.to_dict(),
            "output_values": output_values,
        }
        return enriched, debug_payload, pitchbook_lookup

    def _apply_commitment_probe(
        self,
        row: MasterRow,
        bundle: EvidenceBundle,
        decision: ClassificationDecision,
        evidence_path: Path,
        metrics_tracker: RowMetricsTracker | None,
    ) -> tuple[EvidenceBundle, ClassificationDecision, bool]:
        bundle, commitment_probe_added = self.commitment_probe.maybe_probe(row, bundle, decision, metrics_tracker=metrics_tracker)
        if not commitment_probe_added:
            return bundle, decision, False
        save_evidence_bundle(
            evidence_path,
            row,
            bundle.evidence,
            canonical_website=bundle.website,
            resolved_via=bundle.resolved_via,
            warnings=bundle.warnings,
            trace=bundle.trace,
        )
        return bundle, self.llm.extract_commitment_update(row, bundle, decision, metrics_tracker=metrics_tracker), True

    def _qa_or_skip(
        self,
        row: MasterRow,
        bundle: EvidenceBundle,
        decision: ClassificationDecision,
        metrics_tracker: RowMetricsTracker | None,
        *,
        changed_by_probe: bool,
    ) -> QAResult:
        if self._should_run_model_qa(decision, bundle, changed_by_probe=changed_by_probe, changed_by_pitchbook=False):
            return self.llm.qa(row, bundle, decision, metrics_tracker=metrics_tracker)
        return QAResult(passes=True, issues=[], review_recommended=False, adjusted_ai_confidence=decision.ai_confidence)

    def _should_run_model_qa(
        self,
        decision: ClassificationDecision,
        bundle: EvidenceBundle,
        *,
        changed_by_probe: bool,
        changed_by_pitchbook: bool,
    ) -> bool:
        mode = self.config.qa_mode.strip().lower()
        if mode == "off":
            return False
        if mode == "always":
            return True
        if changed_by_probe or changed_by_pitchbook:
            return True
        values = decision.values
        if decision.ai_confidence == "Low":
            return True
        if values.get("LP / Adviser Role") in {"Not Clear", "Both"}:
            return True
        if values.get("Entity Type") in {"Unclear", "Other"}:
            return True
        if values.get("LP / Adviser Role") == "Direct LP" and values.get("LP Commitment Evidence") not in {
            "Named external fund commitment found",
            "General external-manager allocation evidence only",
        }:
            return True
        if values.get("Fund V Fit") in {"High", "Medium"} or values.get("Research Relevance") == "High":
            return True
        if len(bundle.evidence) < 2:
            return True
        return False

    def _should_escalate_agentic(self, bundle: EvidenceBundle, decision: ClassificationDecision) -> bool:
        if self.config.evidence_mode != "hybrid" or not self.config.agentic_escalation_enabled:
            return False
        values = decision.values
        relevant = values.get("Research Relevance") in {"High", "Medium"} or values.get("Fund V Fit") in {"High", "Medium", "Too Early to Tell"}
        if self.config.agentic_escalation_only_if_relevant and not relevant:
            return False
        unresolved = (
            values.get("LP / Adviser Role") in {"Not Clear", "Both"}
            or values.get("Entity Type") in {"Unclear", "Other"}
            or values.get("Deployment Status") in {"Unclear", "Possibly Deploying"}
            or len(bundle.evidence) < 2
        )
        missing_commitments = values.get("Specific LP Commitments Found") in {"", "None found", "Unclear"} and relevant
        return unresolved or missing_commitments

    def _preflight_pitchbook(self) -> None:
        if not self.config.pitchbook_enabled or not self.config.pitchbook_preflight_enabled:
            return
        self.config.pitchbook_browser_available = pitchbook_browser_is_available(self.config)
        if not self.config.pitchbook_browser_available:
            print("PitchBook skipped for this run: browser endpoint unavailable.")

    def _error_result(self, row: MasterRow, error_message: str) -> tuple[EnrichedRow, dict[str, object], PitchBookLookupResult]:
        processed_at = datetime.now(timezone.utc).isoformat()
        evidence_path = Path(self.config.evidence_dir) / f"{slugify(row.entity_name)}-error.json"
        error_payload = {
            "row_index": row.row_index,
            "entity_name": row.entity_name,
            "processed_at": processed_at,
            "error": error_message,
            "raw": row.raw,
        }
        ensure_parent(evidence_path)
        evidence_path.write_text(json.dumps(error_payload, indent=2), encoding="utf-8")
        values = {
            "Entity Name": row.entity_name,
            "Website": row.website,
            "Entity Type": "Unclear",
            "LP / Adviser Role": "Not Clear",
            "Business Status": "Unclear",
            "Impact Orientation": "Unclear",
            "Deployment Status": "Unclear",
            "Discretionary Capital Role": "Unclear",
            "Research Relevance": "Unclear",
            "Fund V Fit": "Too Early to Tell",
            "Specific LP Commitments Found": "Unclear",
            "LP Commitment Evidence": "Unclear",
            "Impact DDQ Signal": "Unclear",
            "Sources": "",
            "Key Evidence / Rationale": f"* Processing Error: {error_message}",
            "AI Confidence": "Low",
            "Notes": row.notes,
            "Processed At": processed_at,
            "Evidence File": str(evidence_path),
        }
        review_notes = [f"Processing failed: {error_message}"]
        enriched = EnrichedRow(
            row_index=row.row_index,
            values=values,
            human_review_recommended=True,
            review_notes=review_notes,
            evidence_path=evidence_path,
        )
        debug_payload = {
            "row_index": row.row_index,
            "entity_name": row.entity_name,
            "error": error_message,
            "output_values": values,
            "evidence": {"trace": {"stopping_reason": "error"}, "error": error_message},
        }
        lookup = PitchBookLookupResult(
            attempted=False,
            triggered=False,
            status="row_error",
            notes_or_errors=error_message,
        )
        return enriched, debug_payload, lookup

    def _select_rows(self, rows: list[MasterRow]) -> list[MasterRow]:
        entity_name = self.runtime_filters.get("entity_name")
        row_index = self.runtime_filters.get("row_index")
        row_start = self.runtime_filters.get("row_start")
        row_end = self.runtime_filters.get("row_end")
        selected = rows
        if entity_name:
            target = str(entity_name).strip().lower()
            selected = [row for row in selected if row.entity_name.strip().lower() == target]
        if row_index is not None:
            selected = [row for row in selected if row.row_index == int(row_index)]
        else:
            if row_start is not None:
                selected = [row for row in selected if row.row_index >= int(row_start)]
            if row_end is not None:
                selected = [row for row in selected if row.row_index <= int(row_end)]
        return [row for row in selected if row.entity_name.strip()]

    def _write_debug_payload(self, debug_records: list[dict[str, object]]) -> None:
        debug_dir = self.config.debug_dir
        if debug_dir is None:
            return
        debug_dir.mkdir(parents=True, exist_ok=True)
        for payload in debug_records:
            path = debug_dir / f"{payload['row_index']:04d}-{slugify(str(payload['entity_name']))}.json"
            path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    def _append_run_log(self, summary: dict[str, object]) -> None:
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        log_path = self.config.log_dir / f"run-{timestamp}.json"
        ensure_parent(log_path)
        log_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")

    def _pitchbook_metrics_row(self, row: MasterRow, lookup, human_review_recommended: bool) -> dict[str, str]:
        priority_trigger = lookup.priority_score >= self.config.pitchbook_priority_threshold or any(
            str(reason).startswith("priority_") for reason in lookup.priority_reasons
        )
        return {
            "processed_at": datetime.now(timezone.utc).isoformat(),
            "row_index": str(row.row_index),
            "entity_name": row.entity_name,
            "uncertainty_trigger": "TRUE" if bool(lookup.uncertainty_reasons) else "FALSE",
            "uncertainty_reasons": "|".join(lookup.uncertainty_reasons),
            "priority_trigger": "TRUE" if priority_trigger else "FALSE",
            "priority_score": str(lookup.priority_score),
            "priority_reasons": "|".join(lookup.priority_reasons),
            "pitchbook_attempted": "TRUE" if lookup.attempted else "FALSE",
            "pitchbook_status": lookup.status,
            "match_status": lookup.match_status,
            "candidate_count": str(lookup.candidate_count),
            "lookup_success": "TRUE" if lookup.lookup_success else "FALSE",
            "lookup_runtime_seconds": f"{lookup.runtime_seconds:.3f}",
            "profile_opened": "TRUE" if bool(lookup.final_url and "/profile/" in lookup.final_url) else "FALSE",
            "fields_extracted_count": str(sum(1 for value in lookup.fields.values() if value)),
            "material_identity_change": "TRUE" if lookup.material_identity_change else "FALSE",
            "material_activity_change": "TRUE" if lookup.material_activity_change else "FALSE",
            "material_priority_change": "TRUE" if lookup.material_priority_change else "FALSE",
            "classification_changed": "TRUE" if lookup.classification_changed else "FALSE",
            "final_human_review_recommended": "TRUE" if human_review_recommended else "FALSE",
            "notes_or_errors": lookup.notes_or_errors,
        }
