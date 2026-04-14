from __future__ import annotations

import argparse
import contextlib
import io
import unittest

from lp_enrichment.cli import _resolve_row_bounds


class CliRangeTests(unittest.TestCase):
    def test_row_range_parses_inclusive_bounds(self) -> None:
        parser = argparse.ArgumentParser()
        start, end = _resolve_row_bounds(parser, None, None, None, "3:7")
        self.assertEqual((start, end), (3, 7))

    def test_row_index_conflicts_with_range(self) -> None:
        parser = argparse.ArgumentParser()
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                _resolve_row_bounds(parser, 2, 3, 7, None)


if __name__ == "__main__":
    unittest.main()
