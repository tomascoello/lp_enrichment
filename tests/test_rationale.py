from __future__ import annotations

import unittest

from lp_enrichment.rationale import format_key_evidence_rationale


class RationaleFormattingTests(unittest.TestCase):
    def test_formats_exact_bulleted_structure(self) -> None:
        rationale = format_key_evidence_rationale(
            {
                "Entity Type": "Public materials describe the organization as a family office",
                "LP / Adviser Role": "The sources suggest direct investing rather than pure advisory work",
                "Business Status": "Recent public materials indicate current operations",
                "Impact Orientation": "Climate references are present but not enough for a core impact claim",
                "Deployment Status": "The evidence suggests possible deployment but not enough for high confidence",
                "Discretionary Capital Role": "The evidence indicates some control over capital allocation",
                "Research Relevance": "The entity appears relevant for shortlist review",
                "Fund V Fit": "The current evidence supports a medium-fit starting point",
            }
        )

        expected = "\n".join(
            [
                "* Entity Type: Public materials describe the organization as a family office.",
                "* LP / Adviser Role: The sources suggest direct investing rather than pure advisory work.",
                "* Business Status: Recent public materials indicate current operations.",
                "* Impact Orientation: Climate references are present but not enough for a core impact claim.",
                "* Deployment Status: The evidence suggests possible deployment but not enough for high confidence.",
                "* Discretionary Capital Role: The evidence indicates some control over capital allocation.",
                "* Research Relevance: The entity appears relevant for shortlist review.",
                "* Fund V Fit: The current evidence supports a medium-fit starting point.",
            ]
        )
        self.assertEqual(rationale, expected)


if __name__ == "__main__":
    unittest.main()
