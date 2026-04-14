from __future__ import annotations

import unittest

from lp_enrichment.evidence_pipeline import _infer_scripted_stop_reason


class StoppingRuleTests(unittest.TestCase):
    def test_reports_no_canonical_website(self) -> None:
        reason = _infer_scripted_stop_reason([], "", [])
        self.assertEqual(reason, "no_canonical_website")

    def test_reports_no_evidence_when_warnings_exist(self) -> None:
        reason = _infer_scripted_stop_reason([], "https://example.com", ["fetch failed"])
        self.assertEqual(reason, "no_evidence_collected")

    def test_reports_completed_when_some_evidence_exists(self) -> None:
        reason = _infer_scripted_stop_reason([object()], "https://example.com", [])
        self.assertEqual(reason, "collector_completed")


if __name__ == "__main__":
    unittest.main()
