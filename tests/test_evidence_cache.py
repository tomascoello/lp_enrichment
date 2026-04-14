from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from lp_enrichment.evidence_store import load_evidence_bundle, save_evidence_bundle
from lp_enrichment.models import EvidenceRecord, MasterRow


class EvidenceCacheTests(unittest.TestCase):
    def test_existing_evidence_bundle_is_reusable(self) -> None:
        row = MasterRow(row_index=0, entity_name="Cached LP", website="https://cached.example")
        record = EvidenceRecord(
            evidence_id="official-1",
            entity_name="Cached LP",
            canonical_website="https://cached.example",
            source_type="website",
            source_label="Website",
            url="https://cached.example",
            title="Cached LP",
            snippet="Cached LP manages climate-focused allocations.",
            collected_at="2026-04-02T00:00:00+00:00",
            confidence="Medium",
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "cached-lp.json"
            save_evidence_bundle(
                path,
                row,
                [record],
                canonical_website="https://cached.example",
                resolved_via="input",
                warnings=["cached"],
            )
            bundle = load_evidence_bundle(path)

        self.assertEqual(bundle.entity_name, "Cached LP")
        self.assertEqual(bundle.warnings, ["cached"])
        self.assertEqual(len(bundle.evidence), 1)


if __name__ == "__main__":
    unittest.main()
