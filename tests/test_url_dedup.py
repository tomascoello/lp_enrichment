from __future__ import annotations

import unittest

from lp_enrichment.evidence_pipeline import dedupe_evidence
from lp_enrichment.models import EvidenceRecord
from lp_enrichment.page_fetcher import dedupe_urls


class UrlDedupTests(unittest.TestCase):
    def test_dedupes_urls_with_query_and_fragment_variants(self) -> None:
        urls = [
            "https://example.com/about?ref=home",
            "https://example.com/about#team",
            "https://example.com/about/",
        ]
        deduped = dedupe_urls(urls)
        self.assertEqual(deduped, ["https://example.com/about"])

    def test_dedupes_evidence_by_url_and_label(self) -> None:
        record_a = EvidenceRecord(
            evidence_id="1",
            entity_name="Example",
            canonical_website="https://example.com",
            source_type="website",
            source_label="Website",
            url="https://example.com/about",
            title="About",
            snippet="Snippet A",
            collected_at="2026-04-02T00:00:00+00:00",
        )
        record_b = EvidenceRecord(
            evidence_id="2",
            entity_name="Example",
            canonical_website="https://example.com",
            source_type="website",
            source_label="Website",
            url="https://example.com/about",
            title="About",
            snippet="Snippet B",
            collected_at="2026-04-02T00:00:00+00:00",
        )
        deduped = dedupe_evidence([record_a, record_b])
        self.assertEqual(len(deduped), 1)


if __name__ == "__main__":
    unittest.main()
