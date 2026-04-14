from __future__ import annotations

import unittest

from lp_enrichment.metrics import estimate_cost_usd, extract_usage_fields


class _Details:
    def __init__(self, cached_tokens: int) -> None:
        self.cached_tokens = cached_tokens


class _Usage:
    def __init__(self) -> None:
        self.input_tokens = 1200
        self.output_tokens = 300
        self.input_tokens_details = _Details(cached_tokens=200)


class _Response:
    def __init__(self) -> None:
        self.usage = _Usage()


class MetricsTests(unittest.TestCase):
    def test_extract_usage_fields_reads_response_usage(self) -> None:
        usage = extract_usage_fields(_Response())
        self.assertEqual(
            usage,
            {"input_tokens": 1200, "cached_input_tokens": 200, "output_tokens": 300},
        )

    def test_estimate_cost_uses_per_model_buckets(self) -> None:
        cost = estimate_cost_usd(
            {
                "gpt-test": {
                    "input": 1.0,
                    "cached_input": 0.5,
                    "output": 2.0,
                }
            },
            {
                "gpt-test": {
                    "input_tokens": 1_000_000,
                    "cached_input_tokens": 1_000_000,
                    "output_tokens": 1_000_000,
                }
            },
        )
        self.assertEqual(cost, 3.5)


if __name__ == "__main__":
    unittest.main()
