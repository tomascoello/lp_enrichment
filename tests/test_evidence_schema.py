from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from lp_enrichment.evidence_store import load_evidence_bundle, save_evidence_bundle
from lp_enrichment.models import EvidenceRecord, MasterRow


class EvidenceSchemaTests(unittest.TestCase):
    def test_saves_and_loads_rich_evidence_schema(self) -> None:
        row = MasterRow(row_index=0, entity_name="Example LP", website="https://example.com")
        record = EvidenceRecord(
            evidence_id="official-1",
            entity_name="Example LP",
            canonical_website="https://example.com",
            source_type="website",
            source_label="Website",
            url="https://example.com/about",
            title="About Example",
            snippet="Example LP invests in climate solutions through direct and fund commitments.",
            collected_at="2026-04-02T00:00:00+00:00",
            domain="example.com",
            evidence_summary="Website evidence: Example LP invests in climate solutions.",
            relevant_fields=["LP / Adviser Role", "Impact Orientation"],
            raw_excerpt="Example LP invests in climate solutions through direct and fund commitments.",
            confidence="Medium",
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "example-lp.json"
            save_evidence_bundle(
                path,
                row,
                [record],
                canonical_website="https://example.com",
                resolved_via="input",
                warnings=[],
            )
            reloaded = load_evidence_bundle(path)

        self.assertEqual(reloaded.website, "https://example.com")
        self.assertEqual(reloaded.resolved_via, "input")
        self.assertEqual(reloaded.evidence[0].canonical_website, "https://example.com")
        self.assertEqual(reloaded.evidence[0].relevant_fields, ["LP / Adviser Role", "Impact Orientation"])


if __name__ == "__main__":
    unittest.main()
