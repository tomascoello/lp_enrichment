from __future__ import annotations

import csv
import tempfile
import unittest
from pathlib import Path

from lp_enrichment.evidence_pipeline import _fetch_once
from lp_enrichment.io_master import SpreadsheetData, write_enriched_rows
from lp_enrichment.models import EnrichedRow, EvidenceBundle, EvidenceRecord, FetchedPage, QAResult
from lp_enrichment.page_fetcher import assess_extraction_quality
from lp_enrichment.qa import apply_review_logic
from lp_enrichment.web_search import is_low_value_source_url


class _SessionStub:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def get(self, url, timeout, allow_redirects):
        self.calls.append(url)
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


class _ResponseStub:
    def __init__(self, url: str, text: str = "<html><title>Title</title><body>Hello world " + ("text " * 50) + "</body></html>", status_code: int = 200):
        self.url = url
        self.text = text
        self.status_code = status_code
        self.headers = {"Content-Type": "text/html"}


class ReliabilityTests(unittest.TestCase):
    def test_duplicate_normalized_urls_are_fetched_only_once(self) -> None:
        session = _SessionStub([_ResponseStub("https://www.example.com/about")])
        trace = {"rejected_urls": [], "urls_fetched": [], "fetched_page_count": 0}
        seen_urls: set[str] = set()
        failed_urls: set[str] = set()

        page_one = _fetch_once(session, "https://EXAMPLE.com/about/", 5, trace, seen_urls, failed_urls, "Website")
        page_two = _fetch_once(session, "https://www.example.com/about?ref=1", 5, trace, seen_urls, failed_urls, "Web")

        self.assertIsNotNone(page_one)
        self.assertIsNone(page_two)
        self.assertEqual(session.calls, ["https://example.com/about"])
        self.assertEqual(trace["fetched_page_count"], 1)

    def test_repeated_failed_urls_are_not_retried(self) -> None:
        session = _SessionStub([Exception("boom")])
        trace = {"rejected_urls": [], "urls_fetched": [], "fetched_page_count": 0}
        seen_urls: set[str] = set()
        failed_urls: set[str] = set()

        first = _fetch_once(session, "https://example.com/missing", 5, trace, seen_urls, failed_urls, "Website")
        second = _fetch_once(session, "https://example.com/missing/", 5, trace, seen_urls, failed_urls, "Website")

        self.assertIsNone(first)
        self.assertIsNone(second)
        self.assertEqual(session.calls, ["https://example.com/missing"])
        self.assertIn("example.com/missing", failed_urls)

    def test_low_value_supporting_sources_are_filtered(self) -> None:
        self.assertTrue(is_low_value_source_url("https://www.linkedin.com/in/example-person", "Example Person | LinkedIn", "Profile text"))
        self.assertTrue(is_low_value_source_url("https://www.buzzfile.com/business/Example-Co-555-555-5555", "Example Co Company Profile", "Short profile text"))
        self.assertTrue(is_low_value_source_url("https://www.yahoo.com/entertainment/example-story", "Example Story", "News snippet"))

    def test_failed_source_resolution_pushes_review_required(self) -> None:
        bundle = EvidenceBundle(
            entity_name="Example",
            normalized_entity_name="example",
            website="https://example.com",
            collected_at="2026-04-03T00:00:00+00:00",
            evidence=[],
            trace={"review_reasons": ["failed_source_resolution"], "stopping_reason": "failed_source_resolution"},
        )
        decision = type("Decision", (), {"values": {"LP / Adviser Role": "Not Clear", "Deployment Status": "Unclear", "Discretionary Capital Role": "Unclear"}, "review_notes": [], "ai_confidence": "Low"})()
        qa_result = QAResult(passes=False, issues=[], review_recommended=False, adjusted_ai_confidence="Low")

        review, notes = apply_review_logic(decision, bundle, qa_result)
        self.assertTrue(review)
        self.assertIn("failed_source_resolution", notes)

    def test_garbled_extraction_is_detected(self) -> None:
        quality, flags = assess_extraction_quality("Title", "â€™ â€œ Ã \ufffd " * 40)
        self.assertEqual(quality, "low")
        self.assertIn("garbled_encoding", flags)

    def test_csv_output_handles_multiline_rationale_safely(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            input_path = root / "input.csv"
            input_path.write_text("LP Name,Domain\nExample,example.com\n", encoding="utf-8")
            spreadsheet = SpreadsheetData(
                path=input_path,
                kind="csv",
                fieldnames=["LP Name", "Domain"],
                rows=[
                    type("Row", (), {"row_index": 0, "entity_name": "Example", "website": "example.com", "notes": "", "raw": {"LP Name": "Example", "Domain": "example.com"}})()
                ],
            )
            output_path = root / "output.csv"
            enriched = EnrichedRow(
                row_index=0,
                values={
                    "Entity Name": "Example",
                    "Website": "https://example.com",
                    "Entity Type": "Unclear",
                    "LP / Adviser Role": "Not Clear",
                    "Business Status": "Unclear",
                    "Impact Orientation": "Unclear",
                    "Deployment Status": "Unclear",
                    "Discretionary Capital Role": "Unclear",
                    "Research Relevance": "Low",
                    "Fund V Fit": "Too Early to Tell",
                    "Sources": "Website: https://example.com",
                    "Key Evidence / Rationale": "* Entity Type: One line.\n* LP / Adviser Role: Another line.",
                    "AI Confidence": "Low",
                    "Notes": "Line one\nLine two",
                },
                human_review_recommended=True,
                review_notes=["failed_source_resolution"],
                evidence_path=root / "evidence.json",
            )

            write_enriched_rows(spreadsheet, [enriched], output_path=output_path)
            with output_path.open("r", newline="", encoding="utf-8") as handle:
                rows = list(csv.DictReader(handle))

            self.assertEqual(len(rows), 1)
            self.assertIn("\n", rows[0]["Key Evidence / Rationale"])
            self.assertEqual(rows[0]["LP Name"], "Example")


if __name__ == "__main__":
    unittest.main()
