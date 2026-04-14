from __future__ import annotations

import unittest

from lp_enrichment.agentic_evidence import (
    _bucket_status_from_evidence,
    _deterministic_probe_candidates,
    _eligible_candidates,
    _has_recent_activity_signal,
    _is_repeated_fetch_choice,
    _is_url_eligible,
    _normalize_retrieval_assessment,
    _prune_candidates_for_bucket,
    _recent_activity_tier,
)
from lp_enrichment.models import EvidenceRecord, MasterRow


class AgenticGuardTests(unittest.TestCase):
    def test_eligible_candidates_excludes_fetched_and_failed_urls(self) -> None:
        candidates = [
            {"url": "https://example.com"},
            {"url": "https://www.example.com/about"},
            {"url": "https://example.com/news"},
        ]
        fetched_urls = {"example.com/", "example.com/about"}
        failed_urls = {"example.com/news"}

        eligible = _eligible_candidates(candidates, fetched_urls, failed_urls)

        self.assertEqual(eligible, [])

    def test_url_eligibility_uses_normalized_dedupe_key(self) -> None:
        fetched_urls = {"example.com/about"}
        failed_urls = set()

        self.assertFalse(_is_url_eligible("https://www.example.com/about?ref=1", fetched_urls, failed_urls))
        self.assertTrue(_is_url_eligible("https://example.com/team", fetched_urls, failed_urls))

    def test_repeated_fetch_choice_detects_same_urls(self) -> None:
        trace = {
            "decision_trace": [
                {"action": "fetch", "urls": ["https://www.31ventures.jp/en", "https://www.mitsuifudosan.co.jp/english/corporate/news/2020/0916"]},
                {"action": "fetch", "urls": ["https://31ventures.jp/en", "https://mitsuifudosan.co.jp/english/corporate/news/2020/0916"]},
            ]
        }

        self.assertTrue(
            _is_repeated_fetch_choice(
                trace,
                [
                    "https://www.31ventures.jp/en",
                    "https://www.mitsuifudosan.co.jp/english/corporate/news/2020/0916",
                ],
            )
        )

    def test_repeated_fetch_choice_does_not_fire_for_new_pair(self) -> None:
        trace = {
            "decision_trace": [
                {"action": "fetch", "urls": ["https://example.com/a", "https://example.com/b"]},
                {"action": "search", "urls": []},
            ]
        }

        self.assertFalse(
            _is_repeated_fetch_choice(
                trace,
                [
                    "https://example.com/a",
                    "https://example.com/c",
                ],
            )
        )

    def test_recent_activity_candidates_use_operating_surface_root(self) -> None:
        evidence = [
            EvidenceRecord(
                evidence_id="agent-1",
                entity_name="Example Ventures",
                canonical_website="https://parent.example.com",
                source_type="web",
                source_label="Web",
                url="https://www.31ventures.jp/en/fund",
                title="FUND | 31ventures",
                snippet="We operate two CVC funds for startups.",
                collected_at="2026-04-07T00:00:00+00:00",
                relevant_fields=["Entity Type", "Deployment Status"],
                raw_excerpt="We operate two CVC funds for startups.",
            )
        ]
        urls = _deterministic_probe_candidates(
            canonical_website="https://parent.example.com",
            evidence=evidence,
            bucket="recency",
        )
        self.assertIn("https://www.31ventures.jp/en/news", urls)

    def test_recent_activity_signal_detects_published_or_news_like_evidence(self) -> None:
        evidence = [
            EvidenceRecord(
                evidence_id="agent-1",
                entity_name="Example",
                canonical_website="https://example.com",
                source_type="web",
                source_label="Web",
                url="https://example.com/news/update",
                title="Example raises new fund",
                snippet="Announced a new close.",
                collected_at="2026-04-07T00:00:00+00:00",
                published_at="2026-01-01",
            )
        ]
        self.assertTrue(_has_recent_activity_signal(evidence))
        self.assertEqual(_recent_activity_tier(evidence, "https://example.com"), "operating_official")

    def test_bucket_status_includes_new_interview_buckets(self) -> None:
        evidence = [
            EvidenceRecord(
                evidence_id="agent-1",
                entity_name="Example",
                canonical_website="https://example.com",
                source_type="website",
                source_label="Website",
                url="https://example.com/impact",
                title="Impact framework",
                snippet="Our impact diligence process includes ESG diligence and a published framework methodology.",
                collected_at="2026-04-07T00:00:00+00:00",
                raw_excerpt="Our impact diligence process includes ESG diligence and a published framework methodology.",
                source_reference={"provisional_buckets": ["identity", "impact_diligence_process", "openness_to_share_diligence_materials"]},
            )
        ]
        status = _bucket_status_from_evidence(evidence, "https://example.com")
        self.assertEqual(status["impact_diligence_process"], "present")
        self.assertEqual(status["openness_to_share_diligence_materials"], "present")

    def test_pruner_prefers_specific_operating_surface_over_parent_probe(self) -> None:
        row = MasterRow(row_index=0, entity_name="31 Ventures (Mitsui Fudosan)", website="https://mitsui-fudosan.co.jp")
        candidates = [
            {"url": "https://mitsui-fudosan.co.jp/about", "source_label": "Website", "reason": "Deterministic core probe candidate."},
            {"url": "https://www.31ventures.jp/en", "source_label": "Web", "reason": "Search hit from query."},
            {"url": "https://www.31ventures.jp/en/fund", "source_label": "Web", "reason": "Search hit from query."},
        ]
        pruned = _prune_candidates_for_bucket(
            candidates,
            row=row,
            canonical_website="https://mitsui-fudosan.co.jp",
            evidence=[],
            bucket="role",
        )
        self.assertEqual(pruned[0]["url"], "https://www.31ventures.jp/en/fund")

    def test_optional_openness_bucket_does_not_block_completion(self) -> None:
        evidence = [
            EvidenceRecord(
                evidence_id="agent-1",
                entity_name="Example Ventures",
                canonical_website="https://example.com",
                source_type="website",
                source_label="Website",
                url="https://example.com/about",
                title="About Example Ventures",
                snippet="Example Ventures is a venture investment platform.",
                collected_at="2026-04-07T00:00:00+00:00",
                raw_excerpt="Example Ventures is a venture investment platform.",
                source_reference={"provisional_buckets": ["identity", "role"]},
            ),
            EvidenceRecord(
                evidence_id="agent-2",
                entity_name="Example Ventures",
                canonical_website="https://example.com",
                source_type="website",
                source_label="Website",
                url="https://example.com/news",
                title="Example Ventures news",
                snippet="2026-01-01 Example Ventures invested in NewCo.",
                collected_at="2026-04-07T00:00:00+00:00",
                raw_excerpt="2026-01-01 Example Ventures invested in NewCo.",
                source_reference={"provisional_buckets": ["recency"]},
            ),
        ]
        assessment = _normalize_retrieval_assessment(
            {
                "sufficient": False,
                "missing_bucket": "openness_to_share_diligence_materials",
                "reason": "No public evidence of openness was found.",
                "followup_query": "Example Ventures methodology reporting",
            },
            evidence,
            "https://example.com",
        )
        self.assertTrue(assessment["sufficient"])
        self.assertEqual(assessment["missing_bucket"], "none")
        self.assertEqual(assessment["followup_query"], "")


if __name__ == "__main__":
    unittest.main()
