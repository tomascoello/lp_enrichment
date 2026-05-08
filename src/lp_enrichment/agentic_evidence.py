from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from .evidence_extraction import evidence_from_page, evidence_from_search_hit
from .evidence_store import evidence_path_for_row, load_evidence_bundle, save_evidence_bundle
from .metrics import RowMetricsTracker, extract_usage_fields
from .models import AppConfig, EvidenceBundle, EvidenceRecord, MasterRow, SearchHit
from .page_fetcher import canonicalize_url, fetch_page, url_dedupe_key
from .utils import compact_domain, ensure_parent, normalize_website, slugify
from .website_discovery import discover_internal_urls
from .web_search import build_search_client, is_low_value_source_url


class AgenticEvidenceCollector:
    """Bounded retriever plus interpreter collector for agentic evidence mode."""

    def __init__(self, config: AppConfig) -> None:
        self.config = config
        try:
            import requests
        except ImportError as exc:
            raise RuntimeError("The requests package is required for evidence collection.") from exc
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": config.user_agent})
        self.search_client = build_search_client(model=config.search_model)
        self.use_mock = config.use_mock_llm or not os.environ.get("OPENAI_API_KEY")

    def collect(
        self,
        row: MasterRow,
        metrics_tracker: RowMetricsTracker | None = None,
        *,
        ignore_cache: bool = False,
    ) -> EvidenceBundle:
        evidence_path = evidence_path_for_row(self.config.evidence_dir, row)
        progress_path = self._progress_path_for_row(row)
        if evidence_path.exists() and not self.config.refresh_evidence and not ignore_cache:
            bundle = load_evidence_bundle(evidence_path)
            bundle.trace.setdefault("mode", "agentic")
            bundle.trace.setdefault("stopping_reason", "cache_hit")
            return bundle

        trace = _empty_trace(mode="agentic")
        evidence: list[EvidenceRecord] = []
        warnings: list[str] = []
        canonical_website = normalize_website(row.website)
        resolved_via = "input" if canonical_website else "unresolved"
        candidates: list[dict[str, str]] = []
        fetched_urls: set[str] = set()
        failed_urls: set[str] = set()

        if canonical_website:
            candidates.append(
                {
                    "url": canonical_website,
                    "source_label": "Website",
                    "reason": "Seed website from spreadsheet.",
                }
            )
            _add_considered(trace, canonical_website, "seed", "Input website seed.")

        canonical_website, resolved_via = self._run_retriever_pass(
            row,
            canonical_website,
            resolved_via,
            candidates,
            evidence,
            warnings,
            trace,
            fetched_urls,
            failed_urls,
            metrics_tracker=metrics_tracker,
            progress_path=progress_path,
            bucket=None,
            query_override="",
            max_queries=2,
            max_fetches=5,
            phase="initial",
            use_ranking_model=True,
        )

        assessment = self._interpret_retrieval_state(
            row,
            canonical_website,
            evidence,
            trace,
            metrics_tracker=metrics_tracker,
        )
        assessment = _normalize_retrieval_assessment(assessment, evidence, canonical_website)
        self._record_interpreter_trace(trace, assessment)
        self._print_progress(trace)
        self._persist_progress_trace(
            progress_path,
            row,
            trace,
            canonical_website=canonical_website or normalize_website(row.website),
            evidence=evidence,
            warnings=warnings,
            status="running",
        )

        missing_bucket = str(assessment.get("missing_bucket", "none"))
        if (
            not bool(assessment.get("sufficient", False))
            and missing_bucket not in {"", "none"}
            and len(evidence) < self.config.max_evidence_items
            and trace["fetched_page_count"] < self.config.max_pages_fetched_total
        ):
            if missing_bucket == "recency":
                trace["recent_activity_objective"] = True
            canonical_website, resolved_via = self._run_retriever_pass(
                row,
                canonical_website,
                resolved_via,
                candidates,
                evidence,
                warnings,
                trace,
                fetched_urls,
                failed_urls,
                metrics_tracker=metrics_tracker,
                progress_path=progress_path,
                bucket=missing_bucket,
                query_override=str(assessment.get("followup_query", "")),
                max_queries=1,
                max_fetches=3,
                phase="followup",
                use_ranking_model=True,
            )
            assessment = self._interpret_retrieval_state(
                row,
                canonical_website,
                evidence,
                trace,
                metrics_tracker=metrics_tracker,
            )
            assessment = _normalize_retrieval_assessment(assessment, evidence, canonical_website)
            missing_bucket = str(assessment.get("missing_bucket", "none"))
            self._record_interpreter_trace(trace, assessment)
            self._print_progress(trace)
            self._persist_progress_trace(
                progress_path,
                row,
                trace,
                canonical_website=canonical_website or normalize_website(row.website),
                evidence=evidence,
                warnings=warnings,
                status="running",
            )

        trace["bucket_status"] = _bucket_status_from_evidence(evidence, canonical_website)
        trace["operating_surface_status"] = _operating_surface_status(canonical_website, evidence)
        trace["recent_activity_tier"] = _recent_activity_tier(evidence, canonical_website)
        if not trace["stopping_reason"]:
            if bool(assessment.get("sufficient", False)):
                trace["stopping_reason"] = "interpreter_sufficient"
            elif missing_bucket not in {"", "none"}:
                trace["stopping_reason"] = f"missing_bucket_{missing_bucket}"
            elif trace["fetched_page_count"] >= self.config.max_pages_fetched_total:
                trace["stopping_reason"] = "fetch_limit_reached"
            elif trace["search_rounds"] >= self.config.max_search_rounds:
                trace["stopping_reason"] = "search_limit_reached"
            else:
                trace["stopping_reason"] = "no_eligible_candidates_remaining"

        if not trace["stopping_reason"]:
            trace["stopping_reason"] = "collector_completed"

        if not evidence:
            _add_review_reason(trace, "fallback_only_evidence")
            top_candidates = [
                candidate for candidate in candidates
                if candidate.get("source_label") != "Website"
            ][: min(2, self.config.max_evidence_items)]
            for candidate in top_candidates:
                evidence.append(
                    evidence_from_search_hit(
                        entity_name=row.entity_name,
                        canonical_website=canonical_website or normalize_website(row.website),
                        evidence_id=f"agent-fallback-{len(evidence) + 1}",
                        hit=SearchHit(
                            title=str(candidate.get("title", "")),
                            url=str(candidate.get("url", "")),
                            snippet=str(candidate.get("snippet", candidate.get("reason", ""))),
                            source_label=str(candidate.get("source_label", "Web")),
                            published_at=str(candidate.get("published_at", "")),
                            domain=compact_domain(str(candidate.get("url", ""))),
                        ),
                    )
                )
            if evidence and trace["stopping_reason"] == "collector_completed":
                trace["stopping_reason"] = "fallback_search_evidence_only"
        if canonical_website and all(item.source_label != "Website" for item in evidence):
            _add_review_reason(trace, "failed_source_resolution")

        self._persist_progress_trace(
            progress_path,
            row,
            trace,
            canonical_website=canonical_website or normalize_website(row.website),
            evidence=evidence,
            warnings=warnings,
            status="completed",
        )

        return save_evidence_bundle(
            evidence_path,
            row,
            evidence[: self.config.max_evidence_items],
            canonical_website=canonical_website or normalize_website(row.website),
            resolved_via=resolved_via,
            warnings=_dedupe_messages(warnings),
            trace=trace,
        )

    def _progress_path_for_row(self, row: MasterRow) -> Path:
        base_dir = self.config.debug_dir or (self.config.log_dir / "agentic-progress")
        return base_dir / f"agentic-progress-{row.row_index:04d}-{slugify(row.entity_name)}.json"

    def _run_retriever_pass(
        self,
        row: MasterRow,
        canonical_website: str,
        resolved_via: str,
        candidates: list[dict[str, str]],
        evidence: list[EvidenceRecord],
        warnings: list[str],
        trace: dict[str, Any],
        fetched_urls: set[str],
        failed_urls: set[str],
        *,
        metrics_tracker: RowMetricsTracker | None,
        progress_path: Path,
        bucket: str | None,
        query_override: str,
        max_queries: int,
        max_fetches: int,
        phase: str,
        use_ranking_model: bool,
    ) -> tuple[str, str]:
        queries = _retrieval_queries(row, canonical_website, bucket, query_override)
        for query in queries[:max_queries]:
            if phase == "followup":
                if trace["followup_search_rounds"] >= self.config.agentic_followup_search_rounds:
                    break
            elif trace["search_rounds"] >= self.config.max_search_rounds:
                break
            if len(evidence) >= self.config.max_evidence_items:
                trace["stopping_reason"] = "max_evidence_items_reached"
                break
            if trace["fetched_page_count"] >= self.config.max_pages_fetched_total:
                trace["stopping_reason"] = "fetch_limit_reached"
                break
            if phase == "followup":
                trace["followup_search_rounds"] += 1
            else:
                trace["search_rounds"] += 1
            trace["queries_used"].append(query)
            hits = self.search_client.search(
                query,
                max_results=self.config.max_search_results,
                metrics_tracker=metrics_tracker,
            )
            _record_decision_trace(
                trace,
                action="search",
                query=query,
                urls=[],
                reason=f"{phase.capitalize()} retrieval query for {bucket or 'core evidence'}.",
                candidate_count_before=len(candidates),
                evidence_count_before=len(evidence),
                search_rounds_before=int(trace["search_rounds"]),
                fetched_page_count_before=int(trace["fetched_page_count"]),
                usage={"input_tokens": 0, "cached_input_tokens": 0, "output_tokens": 0},
            )
            for hit in hits:
                if is_low_value_source_url(hit.url, hit.title, hit.snippet):
                    _add_rejected(trace, hit.url, hit.source_label, "Low-value search hit filtered.")
                    continue
                if _candidate_exists(candidates, hit.url):
                    _add_rejected(trace, hit.url, hit.source_label, "Duplicate candidate from search hit.")
                    continue
                _add_considered(trace, hit.url, hit.source_label, f"Search hit from query: {query}")
                candidates.append(
                    {
                        "url": hit.url,
                        "source_label": hit.source_label,
                        "reason": f"Search hit from query: {query}",
                        "title": hit.title,
                        "snippet": hit.snippet,
                        "published_at": hit.published_at,
                    }
                )
            self._print_progress(trace)
            self._persist_progress_trace(
                progress_path,
                row,
                trace,
                canonical_website=canonical_website or normalize_website(row.website),
                evidence=evidence,
                warnings=warnings,
                status="running",
            )

        for url in _deterministic_probe_candidates(canonical_website=canonical_website, evidence=evidence, bucket=bucket):
            if _candidate_exists(candidates, url):
                continue
            _add_considered(trace, url, "Website", f"Deterministic {bucket or 'core'} probe candidate.")
            candidates.append(
                {
                    "url": url,
                    "source_label": "Website",
                    "reason": f"Deterministic {bucket or 'core'} probe candidate.",
                }
            )

        for _ in range(max_fetches):
            if len(evidence) >= self.config.max_evidence_items:
                trace["stopping_reason"] = "max_evidence_items_reached"
                break
            if trace["fetched_page_count"] >= self.config.max_pages_fetched_total:
                trace["stopping_reason"] = "fetch_limit_reached"
                break
            eligible = _eligible_candidates(candidates, fetched_urls, failed_urls)
            if not eligible:
                break
            shortlist = _prune_candidates_for_bucket(
                eligible,
                row=row,
                canonical_website=canonical_website,
                evidence=evidence,
                bucket=bucket,
            )
            next_candidate = (
                self._choose_candidate_with_model(
                    row=row,
                    canonical_website=canonical_website,
                    evidence=evidence,
                    trace=trace,
                    bucket=bucket,
                    candidates=shortlist,
                    metrics_tracker=metrics_tracker,
                )
                if use_ranking_model
                else shortlist[0]
            )
            url = str(next_candidate.get("url", ""))
            source_label = str(next_candidate.get("source_label", "Web"))
            _record_decision_trace(
                trace,
                action="fetch",
                query="",
                urls=[url],
                reason=str(next_candidate.get("reason", f"{phase.capitalize()} retrieval fetch.")),
                candidate_count_before=len(candidates),
                evidence_count_before=len(evidence),
                search_rounds_before=int(trace["search_rounds"]),
                fetched_page_count_before=int(trace["fetched_page_count"]),
                usage={"input_tokens": 0, "cached_input_tokens": 0, "output_tokens": 0},
            )
            page = self._fetch_candidate(url, source_label, trace, fetched_urls, failed_urls, warnings)
            if page is None:
                self._print_progress(trace)
                self._persist_progress_trace(
                    progress_path,
                    row,
                    trace,
                    canonical_website=canonical_website or normalize_website(row.website),
                    evidence=evidence,
                    warnings=warnings,
                    status="running",
                )
                continue
            canonical_website, resolved_via = _maybe_refine_operating_surface(
                row=row,
                current_website=canonical_website,
                page=page,
                resolved_via=resolved_via,
            )
            record = evidence_from_page(
                entity_name=row.entity_name,
                canonical_website=canonical_website or normalize_website(row.website),
                evidence_id=f"agent-{len(evidence) + 1}",
                source_label=source_label,
                source_type=source_label.lower(),
                page=page,
            )
            if record is not None:
                record.source_reference = {
                    **record.source_reference,
                    "provisional_buckets": _provisional_buckets_for_text(record.url, record.title, record.snippet),
                    "retrieval_phase": phase,
                }
                evidence.append(record)
                if canonical_website and compact_domain(page.final_url) == compact_domain(canonical_website):
                    for discovered in discover_internal_urls(page, canonical_website, self.config.max_official_pages):
                        if _candidate_exists(candidates, discovered):
                            continue
                        _add_considered(trace, discovered, "Website", "Discovered from fetched official page.")
                        candidates.append(
                            {
                                "url": discovered,
                                "source_label": "Website",
                                "reason": "Discovered from fetched official page.",
                            }
                        )
            self._print_progress(trace)
            self._persist_progress_trace(
                progress_path,
                row,
                trace,
                canonical_website=canonical_website or normalize_website(row.website),
                evidence=evidence,
                warnings=warnings,
                status="running",
            )
        return canonical_website, resolved_via

    def _choose_candidate_with_model(
        self,
        *,
        row: MasterRow,
        canonical_website: str,
        evidence: list[EvidenceRecord],
        trace: dict[str, Any],
        bucket: str | None,
        candidates: list[dict[str, str]],
        metrics_tracker: RowMetricsTracker | None = None,
    ) -> dict[str, str]:
        if not candidates:
            return {}
        if self.use_mock or len(candidates) == 1:
            return candidates[0]
        try:
            from openai import OpenAI
        except ImportError as exc:
            raise RuntimeError("The openai package is required for candidate ranking.") from exc

        client = OpenAI()
        candidate_block = [
            {
                "index": index,
                "url": item.get("url", ""),
                "source_label": item.get("source_label", "Web"),
                "reason": item.get("reason", ""),
                "title": item.get("title", ""),
                "snippet": item.get("snippet", ""),
            }
            for index, item in enumerate(candidates)
        ]
        evidence_block = [
            {
                "url": item.url,
                "source_label": item.source_label,
                "title": item.title,
                "raw_excerpt": item.raw_excerpt,
                "provisional_buckets": item.source_reference.get("provisional_buckets", []),
            }
            for item in evidence[:6]
        ]
        response = client.responses.create(
            model=self.config.ranking_model,
            text={
                "format": {
                    "type": "json_schema",
                    "name": "candidate_rank_choice",
                    "schema": {
                        "type": "object",
                        "additionalProperties": False,
                        "properties": {
                            "selected_index": {"type": "integer", "minimum": 0},
                            "reason": {"type": "string"},
                        },
                        "required": ["selected_index", "reason"],
                    },
                    "strict": True,
                }
            },
            input=(
                "You are ranking candidate URLs for a bounded evidence retriever.\n"
                "Choose the single best next URL to fetch.\n"
                "Prioritize the most specific official operating surface over a parent-company seed site.\n"
                "Prefer URLs that best fill the target bucket.\n"
                "Avoid LinkedIn, third-party news, and parent-domain placeholders when a more specific official operating page is present.\n"
                f"Entity: {row.entity_name}\n"
                f"Current canonical website: {canonical_website}\n"
                f"Target bucket: {bucket or 'core'}\n"
                f"Queries already used: {json.dumps(trace.get('queries_used', []))}\n"
                f"Current evidence: {json.dumps(evidence_block)}\n"
                f"Candidate URLs: {json.dumps(candidate_block)}"
            ),
        )
        usage = extract_usage_fields(response)
        if metrics_tracker is not None:
            metrics_tracker.record_model_usage(model=self.config.ranking_model, call_kind="candidate_ranking", **usage)
        output_text = getattr(response, "output_text", "") or ""
        if not output_text:
            return candidates[0]
        try:
            payload = json.loads(output_text)
        except json.JSONDecodeError:
            return candidates[0]
        index = int(payload.get("selected_index", 0) or 0)
        if index < 0 or index >= len(candidates):
            return candidates[0]
        selected = dict(candidates[index])
        selected["reason"] = str(payload.get("reason", selected.get("reason", "")))
        return selected

    def _fetch_candidate(
        self,
        url: str,
        source_label: str,
        trace: dict[str, Any],
        fetched_urls: set[str],
        failed_urls: set[str],
        warnings: list[str],
    ):
        normalized_url = canonicalize_url(url)
        if not normalized_url:
            _add_rejected(trace, url, "fetch_failed", "URL could not be normalized.")
            return None
        dedupe_key = url_dedupe_key(normalized_url)
        if dedupe_key in fetched_urls:
            _add_rejected(trace, normalized_url, "duplicate_fetch", "URL already fetched earlier in this run.")
            return None
        if dedupe_key in failed_urls:
            _add_rejected(trace, normalized_url, "fetch_failed", "Previously failed normalized URL skipped.")
            return None
        page = fetch_page(self.session, normalized_url, self.config.http_timeout_seconds)
        if page is None:
            failed_urls.add(dedupe_key)
            _add_rejected(trace, normalized_url, "fetch_failed", "Page fetch failed or page was not HTML.")
            return None
        final_key = url_dedupe_key(page.final_url)
        if final_key in fetched_urls:
            _add_rejected(trace, page.final_url, "duplicate_fetch", "Duplicate final URL skipped after redirect.")
            return None
        fetched_urls.add(dedupe_key)
        fetched_urls.add(final_key)
        trace["fetched_page_count"] += 1
        trace["urls_fetched"].append(page.final_url)
        if page.extraction_quality == "low":
            _add_review_reason(trace, "low_quality_extraction")
            warnings.append(f"Low-quality extraction on fetched page: {page.final_url}")
            _add_rejected(trace, page.final_url, source_label, "Fetched page extraction quality was too weak.")
            failed_urls.add(final_key)
            return None
        return page

    def _persist_progress_trace(
        self,
        path: Path,
        row: MasterRow,
        trace: dict[str, Any],
        *,
        canonical_website: str,
        evidence: list[EvidenceRecord],
        warnings: list[str],
        status: str,
    ) -> None:
        if not self.config.agentic_persist_progress:
            return
        ensure_parent(path)
        payload = {
            "status": status,
            "row_index": row.row_index,
            "entity_name": row.entity_name,
            "canonical_website": canonical_website,
            "evidence_count": len(evidence),
            "warning_count": len(warnings),
            "trace": trace,
            "warnings": warnings,
        }
        path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    def _interpret_retrieval_state(
        self,
        row: MasterRow,
        canonical_website: str,
        evidence: list[EvidenceRecord],
        trace: dict[str, Any],
        metrics_tracker: RowMetricsTracker | None = None,
    ) -> dict[str, Any]:
        if self.use_mock:
            return _mock_retrieval_assessment(evidence, canonical_website)
        try:
            from openai import OpenAI
        except ImportError as exc:
            raise RuntimeError("The openai package is required for agentic evidence collection.") from exc

        client = OpenAI()
        evidence_block = [
            {
                "url": item.url,
                "source_label": item.source_label,
                "title": item.title,
                "snippet": item.snippet,
                "raw_excerpt": item.raw_excerpt,
                "provisional_buckets": item.source_reference.get("provisional_buckets", []),
            }
            for item in evidence[:10]
        ]
        response = client.responses.create(
            model=self.config.evidence_model,
            text={
                "format": {
                    "type": "json_schema",
                    "name": "retrieval_assessment",
                    "schema": {
                        "type": "object",
                        "additionalProperties": False,
                        "properties": {
                            "sufficient": {"type": "boolean"},
                            "missing_bucket": {
                                "type": "string",
                                "enum": [
                                    "none",
                                    "identity",
                                    "role",
                                    "recency",
                                    "impact_diligence_process",
                                    "openness_to_share_diligence_materials",
                                ],
                            },
                            "reason": {"type": "string"},
                            "followup_query": {"type": "string"},
                        },
                        "required": ["sufficient", "missing_bucket", "reason", "followup_query"],
                    },
                    "strict": True,
                }
            },
            input=(
                "You are the interpreter for a bounded evidence retriever.\n"
                "Decide only whether the current evidence is sufficient, or which single missing bucket justifies one targeted follow-up.\n"
                f"Entity: {row.entity_name}\n"
                f"Current canonical website: {canonical_website}\n"
                f"Search rounds used: {trace['search_rounds']} / {self.config.max_search_rounds}\n"
                f"Follow-up search rounds used: {trace.get('followup_search_rounds', 0)} / {self.config.agentic_followup_search_rounds}\n"
                f"Pages fetched: {trace['fetched_page_count']} / {self.config.max_pages_fetched_total}\n"
                f"Queries already used: {json.dumps(trace.get('queries_used', []))}\n"
                "Buckets:\n"
                "- identity\n"
                "- role\n"
                "- recency\n"
                "- impact_diligence_process\n"
                "- openness_to_share_diligence_materials\n"
                "impact_diligence_process means any public indication of impact diligence, ESG diligence, diligence framework, or decision process.\n"
                "openness_to_share_diligence_materials means explicit openness, suggestive openness, or public methodology/reporting that indicates willingness to share process or materials.\n"
                "openness_to_share_diligence_materials is optional and should not by itself justify more retrieval once identity, role, and recency are already strong.\n"
                "Prefer stopping once identity and role are strong, plus one official recency signal if available.\n"
                "Do not request more retrieval just because third-party evidence exists.\n"
                "If you provide followup_query, write it as a short search-style query, not a conversational instruction.\n"
                "Good examples: '31 Ventures Mitsui Fudosan official site', '31 Ventures Mitsui Fudosan fund portfolio', '31 Ventures Mitsui Fudosan impact diligence'.\n"
                "Bad example: 'Provide official or authoritative sources that clearly define and describe the identity of 31 Ventures related to Mitsui Fudosan.'\n"
                "Keep followup_query concise and keyword-based.\n"
                "If you provide followup_query, it must be materially different from the prior queries already used.\n"
                "Do not merely restate or lightly paraphrase an earlier query.\n"
                "Only propose a follow-up query if it targets the missing bucket in a meaningfully new way.\n"
                f"Current evidence: {json.dumps(evidence_block)}"
            ),
        )
        usage = extract_usage_fields(response)
        if metrics_tracker is not None:
            metrics_tracker.record_model_usage(model=self.config.evidence_model, call_kind="evidence_interpreter", **usage)
        output_text = getattr(response, "output_text", "") or ""
        if not output_text:
            return {
                "sufficient": len(evidence) >= 2,
                "missing_bucket": "none" if len(evidence) >= 2 else "identity",
                "reason": "No interpreter output returned.",
                "followup_query": "",
                "_usage": usage,
            }
        payload = json.loads(output_text)
        payload["_usage"] = usage
        return payload

    def _record_interpreter_trace(self, trace: dict[str, Any], assessment: dict[str, Any]) -> None:
        usage = assessment.get("_usage", {})
        interpreter_trace = trace.setdefault("interpreter_trace", [])
        interpreter_trace.append(
            {
                "step": len(interpreter_trace) + 1,
                "sufficient": bool(assessment.get("sufficient", False)),
                "missing_bucket": str(assessment.get("missing_bucket", "none")),
                "reason": str(assessment.get("reason", "")),
                "followup_query": str(assessment.get("followup_query", "")),
                "input_tokens": int(usage.get("input_tokens", 0) or 0),
                "cached_input_tokens": int(usage.get("cached_input_tokens", 0) or 0),
                "output_tokens": int(usage.get("output_tokens", 0) or 0),
            }
        )

    def _print_progress(self, trace: dict[str, Any]) -> None:
        if not self.config.agentic_print_progress:
            return
        if trace.get("interpreter_trace"):
            current = trace["interpreter_trace"][-1]
            print(
                "[agentic] "
                f"interp={current['step']} "
                f"sufficient={current['sufficient']} "
                f"missing={current['missing_bucket']} "
                f"searches={trace['search_rounds']} "
                f"followup_searches={trace.get('followup_search_rounds', 0)} "
                f"fetches={trace['fetched_page_count']} "
                f"in_tokens={current['input_tokens']} "
                f"out_tokens={current['output_tokens']}",
                flush=True,
            )
            return
        if trace.get("decision_trace"):
            current = trace["decision_trace"][-1]
            print(
                "[agentic] "
                f"step={current['step']} "
                f"action={current['action']} "
                f"searches={trace['search_rounds']} "
                f"followup_searches={trace.get('followup_search_rounds', 0)} "
                f"fetches={trace['fetched_page_count']} "
                f"candidates={current['candidate_count_before']} "
                f"evidence={current['evidence_count_before']}",
                flush=True,
            )


def _empty_trace(*, mode: str) -> dict[str, Any]:
    return {
        "mode": mode,
        "queries_used": [],
        "urls_considered": [],
        "urls_fetched": [],
        "rejected_urls": [],
        "decision_trace": [],
        "interpreter_trace": [],
        "review_reasons": [],
        "recent_activity_objective": False,
        "bucket_status": {},
        "operating_surface_status": "unresolved",
        "recent_activity_tier": "none",
        "search_rounds": 0,
        "followup_search_rounds": 0,
        "fetched_page_count": 0,
        "stopping_reason": "",
    }


def _record_decision_trace(
    trace: dict[str, Any],
    *,
    action: str,
    query: str,
    urls: list[str],
    reason: str,
    candidate_count_before: int,
    evidence_count_before: int,
    search_rounds_before: int,
    fetched_page_count_before: int,
    usage: dict[str, int],
) -> None:
    trace["decision_trace"].append(
        {
            "step": len(trace["decision_trace"]) + 1,
            "action": action,
            "query": query,
            "urls": urls,
            "reason": reason,
            "candidate_count_before": candidate_count_before,
            "evidence_count_before": evidence_count_before,
            "search_rounds_before": search_rounds_before,
            "fetched_page_count_before": fetched_page_count_before,
            "input_tokens": int(usage.get("input_tokens", 0) or 0),
            "cached_input_tokens": int(usage.get("cached_input_tokens", 0) or 0),
            "output_tokens": int(usage.get("output_tokens", 0) or 0),
        }
    )


def _add_considered(trace: dict[str, Any], url: str, source_label: str, reason: str) -> None:
    trace["urls_considered"].append(
        {"url": url, "source_label": source_label, "reason": reason}
    )


def _add_rejected(trace: dict[str, Any], url: str, source_label: str, reason: str) -> None:
    trace["rejected_urls"].append(
        {"url": url, "source_label": source_label, "reason": reason}
    )


def _add_review_reason(trace: dict[str, Any], reason: str) -> None:
    if reason not in trace["review_reasons"]:
        trace["review_reasons"].append(reason)


def _eligible_candidates(
    candidates: list[dict[str, str]],
    fetched_urls: set[str],
    failed_urls: set[str],
) -> list[dict[str, str]]:
    eligible: list[dict[str, str]] = []
    for candidate in candidates:
        if _is_url_eligible(candidate.get("url", ""), fetched_urls, failed_urls):
            eligible.append(candidate)
    return eligible


def _is_url_eligible(url: str, fetched_urls: set[str], failed_urls: set[str]) -> bool:
    dedupe_key = url_dedupe_key(url)
    if not dedupe_key:
        return False
    return dedupe_key not in fetched_urls and dedupe_key not in failed_urls


def _has_recent_activity_signal(evidence: list[EvidenceRecord]) -> bool:
    return _recent_activity_tier(evidence, "") in {"operating_official", "parent_official"}


def _bucket_status_from_evidence(evidence: list[EvidenceRecord], canonical_website: str) -> dict[str, str]:
    buckets = {
        "identity": "missing",
        "role": "missing",
        "recency": "missing",
        "impact_diligence_process": "missing",
        "openness_to_share_diligence_materials": "missing",
    }
    recency_tier = _recent_activity_tier(evidence, canonical_website)
    if evidence:
        buckets["identity"] = "present"
    if _has_role_signal(evidence):
        buckets["role"] = "present"
    if recency_tier != "none":
        buckets["recency"] = recency_tier
    if _has_bucket_signal(evidence, "impact_diligence_process"):
        buckets["impact_diligence_process"] = "present"
    if _has_bucket_signal(evidence, "openness_to_share_diligence_materials"):
        buckets["openness_to_share_diligence_materials"] = "present"
    return buckets


def _has_role_signal(evidence: list[EvidenceRecord]) -> bool:
    for item in evidence:
        lowered = " ".join([item.url.lower(), item.title.lower(), item.snippet.lower(), item.raw_excerpt.lower()])
        if any(token in lowered for token in ("fund", "portfolio", "cvc", "invest", "venture", "startup", "limited partner", "allocator", "manager")):
            return True
    return False


def _has_bucket_signal(evidence: list[EvidenceRecord], bucket: str) -> bool:
    return any(bucket in item.source_reference.get("provisional_buckets", []) for item in evidence)


def _retrieval_queries(
    row: MasterRow,
    canonical_website: str,
    bucket: str | None,
    query_override: str,
) -> list[str]:
    if query_override.strip():
        return [query_override.strip()]
    if bucket == "recency":
        return [f"{row.entity_name} official news"]
    if bucket == "role":
        return [f"{row.entity_name} fund portfolio investments"]
    if bucket == "impact_diligence_process":
        return [f"{row.entity_name} impact diligence ESG process"]
    if bucket == "openness_to_share_diligence_materials":
        return [f"{row.entity_name} methodology reporting questionnaire diligence"]
    if bucket == "identity":
        return [f"{row.entity_name} official site"]
    queries = [row.entity_name]
    if not canonical_website:
        queries.append(f"{row.entity_name} official site")
    else:
        queries.append(f"{row.entity_name} fund portfolio")
    return queries


def _deterministic_probe_candidates(
    *,
    canonical_website: str,
    evidence: list[EvidenceRecord],
    bucket: str | None,
) -> list[str]:
    root = _preferred_operating_surface_root(canonical_website, evidence) or _operating_surface_root(canonical_website)
    if not root:
        return []
    suffixes: tuple[str, ...]
    if bucket == "recency":
        suffixes = ("/news", "/en/news", "/press", "/en/press", "/topics", "/updates")
    elif bucket == "role":
        suffixes = ("/fund", "/portfolio", "/investments", "/strategies", "/about")
    elif bucket == "impact_diligence_process":
        suffixes = ("/impact", "/esg", "/sustainability", "/about")
    elif bucket == "openness_to_share_diligence_materials":
        suffixes = ("/impact", "/reporting", "/sustainability", "/about")
    else:
        suffixes = ("/about", "/fund", "/portfolio", "/news")
    urls: list[str] = []
    for suffix in suffixes:
        candidate = f"{root.rstrip('/')}{suffix}"
        if candidate not in urls:
            urls.append(candidate)
    return urls


def _preferred_operating_surface_root(canonical_website: str, evidence: list[EvidenceRecord]) -> str:
    scored: dict[str, int] = {}
    for item in evidence:
        root = _operating_surface_root(item.url)
        if not root:
            continue
        lowered = " ".join([item.url.lower(), item.title.lower(), item.snippet.lower(), item.raw_excerpt.lower()])
        score = 0
        if any(token in lowered for token in ("fund", "portfolio", "venture", "ventures", "invest", "startup")):
            score += 3
        if item.source_label in {"Website", "Web"}:
            score += 1
        scored[root] = scored.get(root, 0) + score
    if not scored and canonical_website:
        return _operating_surface_root(canonical_website)
    ranked = sorted(scored.items(), key=lambda item: item[1], reverse=True)
    return ranked[0][0] if ranked else ""


def _operating_surface_status(canonical_website: str, evidence: list[EvidenceRecord]) -> str:
    root = _preferred_operating_surface_root(canonical_website, evidence)
    if not root:
        return "unresolved"
    if sum(1 for item in evidence if _operating_surface_root(item.url) == root) >= 2:
        return "strong"
    return "probable"


def _recent_activity_tier(evidence: list[EvidenceRecord], canonical_website: str) -> str:
    operating_root = _preferred_operating_surface_root(canonical_website, evidence) or _operating_surface_root(canonical_website)
    canonical_domain = compact_domain(canonical_website)
    for item in evidence:
        lowered = " ".join([item.url.lower(), item.title.lower(), item.snippet.lower(), item.raw_excerpt.lower()])
        if not any(token in lowered for token in ("/news", "/press", "announced", "invested", "investment", "fund", "portfolio", "2026", "2025", "2024")):
            continue
        root = _operating_surface_root(item.url)
        domain = compact_domain(item.url or item.domain)
        if operating_root and root == operating_root and domain:
            return "operating_official"
        if canonical_domain and domain == canonical_domain and item.source_label in {"Website", "Web"}:
            return "parent_official"
    for item in evidence:
        if item.source_label in {"News", "LinkedIn", "Web"}:
            lowered = " ".join([item.url.lower(), item.title.lower(), item.snippet.lower(), item.raw_excerpt.lower()])
            if any(token in lowered for token in ("announced", "invested", "investment", "funding", "news", "press")):
                return "third_party"
    return "none"


def _operating_surface_root(url: str) -> str:
    normalized = canonicalize_url(url)
    if not normalized:
        return ""
    parsed = urlparse(normalized)
    if not parsed.scheme or not parsed.netloc:
        return ""
    path = (parsed.path or "").rstrip("/")
    lowered = path.lower()
    if lowered.startswith("/en/"):
        return f"{parsed.scheme}://{parsed.netloc}/en"
    if lowered == "/en":
        return f"{parsed.scheme}://{parsed.netloc}/en"
    return f"{parsed.scheme}://{parsed.netloc}"


def _lookup_candidate(candidates: list[dict[str, str]], url: str) -> dict[str, str]:
    for candidate in reversed(candidates):
        if candidate.get("url", "") == url:
            return candidate
    return {}


def _candidate_exists(candidates: list[dict[str, str]], url: str) -> bool:
    dedupe_key = url_dedupe_key(url)
    if not dedupe_key:
        return False
    return any(url_dedupe_key(candidate.get("url", "")) == dedupe_key for candidate in candidates)


def _is_repeated_fetch_choice(trace: dict[str, Any], urls: list[str]) -> bool:
    if not urls:
        return False
    current = tuple(sorted(url_dedupe_key(url) for url in urls if url_dedupe_key(url)))
    if not current:
        return False
    prior_fetches = [
        tuple(sorted(url_dedupe_key(url) for url in item.get("urls", []) if url_dedupe_key(url)))
        for item in trace.get("decision_trace", [])
        if item.get("action") == "fetch"
    ]
    return prior_fetches.count(current) >= 2


def _prune_candidates_for_bucket(
    candidates: list[dict[str, str]],
    *,
    row: MasterRow,
    canonical_website: str,
    evidence: list[EvidenceRecord],
    bucket: str | None,
) -> list[dict[str, str]]:
    operating_root = _preferred_operating_surface_root(canonical_website, evidence) or _operating_surface_root(canonical_website)
    scored: list[tuple[int, dict[str, str]]] = []
    for candidate in candidates:
        url = str(candidate.get("url", ""))
        lowered = " ".join([url.lower(), str(candidate.get("title", "")).lower(), str(candidate.get("snippet", "")).lower()])
        score = 0
        if candidate.get("source_label") == "Website":
            score += 2
        if operating_root and url.startswith(operating_root):
            score += 8
        if any(token in lowered for token in ("ventures", "venture", "fund", "portfolio", "investments", "startup")):
            score += 4
        if bucket == "recency":
            if any(token in lowered for token in ("/news", "/press", "/topics", "/updates")):
                score += 6
            if candidate.get("source_label") in {"LinkedIn", "News"}:
                score -= 4
        elif bucket == "role":
            if any(token in lowered for token in ("/fund", "/portfolio", "/invest", "/strategy")):
                score += 6
        elif bucket == "impact_diligence_process":
            if any(token in lowered for token in ("impact", "esg", "sustainability", "process", "framework")):
                score += 6
        elif bucket == "openness_to_share_diligence_materials":
            if any(token in lowered for token in ("methodology", "reporting", "framework", "questionnaire", "transparency")):
                score += 6
        else:
            if any(token in lowered for token in ("/about", "/fund", "/portfolio", "/news")):
                score += 3
        if any(token in lowered for token in ("linkedin.com", "techcrunch", "prnewswire", "cbinsights.com")):
            score -= 5
        if canonical_website and compact_domain(url) == compact_domain(canonical_website) and not (operating_root and url.startswith(operating_root)):
            score -= 3
        if row.entity_name.lower().split(" (")[0] in lowered:
            score += 1
        scored.append((score, candidate))
    scored.sort(key=lambda item: item[0], reverse=True)
    return [item[1] for item in scored[:5]]


def _maybe_refine_operating_surface(
    *,
    row: MasterRow,
    current_website: str,
    page,
    resolved_via: str,
) -> tuple[str, str]:
    if not current_website:
        return page.final_url, "agentic_search"
    current_root = _operating_surface_root(current_website)
    candidate_root = _operating_surface_root(page.final_url)
    lowered = " ".join([page.final_url.lower(), page.title.lower(), page.text.lower()[:400]])
    if candidate_root != current_root and any(token in lowered for token in ("ventures", "venture", "fund", "portfolio", "invest", row.entity_name.lower().split(" (")[0])):
        return candidate_root or page.final_url, "agentic_refined"
    return current_website, resolved_via


def _provisional_buckets_for_text(url: str, title: str, text: str) -> list[str]:
    lowered = " ".join([url.lower(), title.lower(), text.lower()])
    buckets: list[str] = []
    if any(token in lowered for token in ("about", "company", "who we are", "profile", "overview")):
        buckets.append("identity")
    if any(token in lowered for token in ("fund", "portfolio", "invest", "limited partner", "allocator", "adviser", "manager", "insurance", "family office")):
        buckets.append("role")
    if any(token in lowered for token in ("/news", "/press", "announced", "invested", "investment", "funding", "2026", "2025", "2024")):
        buckets.append("recency")
    if any(token in lowered for token in ("impact diligence", "esg diligence", "diligence process", "framework", "materiality", "impact assessment")):
        buckets.append("impact_diligence_process")
    if any(token in lowered for token in ("methodology", "reporting", "questionnaire", "transparency", "share our approach", "published framework")):
        buckets.append("openness_to_share_diligence_materials")
    return buckets


def _mock_retrieval_assessment(evidence: list[EvidenceRecord], canonical_website: str) -> dict[str, Any]:
    buckets = _bucket_status_from_evidence(evidence, canonical_website)
    missing_bucket = "none"
    for bucket in ("identity", "role", "recency", "impact_diligence_process"):
        value = buckets.get(bucket, "missing")
        if value == "missing":
            missing_bucket = bucket
            break
    sufficient = buckets["identity"] == "present" and buckets["role"] == "present" and buckets["recency"] in {"operating_official", "parent_official", "present"}
    return {
        "sufficient": sufficient,
        "missing_bucket": "none" if sufficient else missing_bucket,
        "reason": "Mock retrieval assessment.",
        "followup_query": "",
        "_usage": {"input_tokens": 0, "cached_input_tokens": 0, "output_tokens": 0},
    }


def _normalize_retrieval_assessment(
    assessment: dict[str, Any],
    evidence: list[EvidenceRecord],
    canonical_website: str,
) -> dict[str, Any]:
    normalized = dict(assessment)
    buckets = _bucket_status_from_evidence(evidence, canonical_website)
    core_ready = (
        buckets["identity"] == "present"
        and buckets["role"] == "present"
        and buckets["recency"] in {"operating_official", "parent_official", "present"}
    )
    if core_ready and normalized.get("missing_bucket") == "openness_to_share_diligence_materials":
        normalized["sufficient"] = True
        normalized["missing_bucket"] = "none"
        normalized["followup_query"] = ""
        reason = str(normalized.get("reason", "")).strip()
        if reason:
            normalized["reason"] = (
                f"{reason} Openness to share diligence materials remains optional and does not block completion."
            )
        else:
            normalized["reason"] = (
                "Openness to share diligence materials remains optional and does not block completion."
            )
    return normalized


def _dedupe_messages(values: list[str]) -> list[str]:
    deduped: list[str] = []
    seen: set[str] = set()
    for value in values:
        if value not in seen:
            seen.add(value)
            deduped.append(value)
    return deduped
