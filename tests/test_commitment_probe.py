from __future__ import annotations

import unittest

from lp_enrichment.commitment_probe import build_commitment_probe_queries, commitment_hit_score, should_run_commitment_probe


class CommitmentProbeTests(unittest.TestCase):
    def test_probe_runs_for_promising_row_with_missing_commitments(self) -> None:
        self.assertTrue(
            should_run_commitment_probe(
                {
                    "Entity Type": "Foundation / Endowment",
                    "LP / Adviser Role": "Direct LP",
                    "Research Relevance": "High",
                    "Fund V Fit": "Medium",
                    "Specific LP Commitments Found": "None found",
                    "LP Commitment Evidence": "No specific commitment found",
                }
            )
        )

    def test_probe_skips_when_named_commitment_already_found(self) -> None:
        self.assertFalse(
            should_run_commitment_probe(
                {
                    "Entity Type": "Foundation / Endowment",
                    "LP / Adviser Role": "Direct LP",
                    "Research Relevance": "High",
                    "Fund V Fit": "Medium",
                    "Specific LP Commitments Found": "Example Climate Fund I",
                    "LP Commitment Evidence": "Named external fund commitment found",
                }
            )
        )

    def test_probe_queries_are_commitment_specific(self) -> None:
        queries = build_commitment_probe_queries("The Kresge Foundation")
        self.assertIn('"The Kresge Foundation" "committed" "Fund"', queries)
        self.assertIn('"The Kresge Foundation" "limited partner" "Fund"', queries)
        self.assertIn('"The Kresge Foundation" site:impactalpha.com "Fund"', queries)

    def test_commitment_hit_scoring_prefers_fund_commitment_hits(self) -> None:
        score = commitment_hit_score(
            "Kresge commits to Inclusiv Southern Equity Fund",
            "The foundation was an anchor investor in the fund final close.",
            "https://impactalpha.com/example",
        )
        self.assertGreaterEqual(score, 4)


if __name__ == "__main__":
    unittest.main()
