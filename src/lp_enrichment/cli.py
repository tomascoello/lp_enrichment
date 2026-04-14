from __future__ import annotations

import argparse
from pathlib import Path

from .config import load_config
from .pipeline import EnrichmentPipeline

try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover - optional at import time, required at runtime only for .env loading
    load_dotenv = None


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="LP enrichment tool v1.")
    parser.add_argument(
        "command",
        nargs="?",
        default="process",
        choices=["process", "collect-evidence"],
        help="Command to run.",
    )
    parser.add_argument("--config", default="config/sample_config.json", help="Path to JSON config.")
    parser.add_argument("--input", help="Override input spreadsheet path.")
    parser.add_argument("--output", help="Override output spreadsheet path.")
    parser.add_argument("--entity-name", help="Process one row by exact entity name.")
    parser.add_argument("--row-index", type=int, help="Process one row by zero-based row index.")
    parser.add_argument("--row-start", type=int, help="Process rows starting at this zero-based row index.")
    parser.add_argument("--row-end", type=int, help="Process rows ending at this zero-based row index, inclusive.")
    parser.add_argument("--row-range", help="Process an inclusive zero-based row range in the form N:M.")
    parser.add_argument("--dry-run", action="store_true", help="Process without writing the spreadsheet output.")
    parser.add_argument("--refresh-evidence", action="store_true", help="Ignore cached evidence and recollect it.")
    parser.add_argument("--debug-dir", help="Optional directory for debug JSON artifacts.")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    row_start, row_end = _resolve_row_bounds(parser, args.row_index, args.row_start, args.row_end, args.row_range)

    try:
        if load_dotenv is not None:
            load_dotenv()
        config, runtime = load_config(
            Path(args.config),
            input_path=Path(args.input) if args.input else None,
            output_path=Path(args.output) if args.output else None,
            entity_override=args.entity_name,
            row_index_override=args.row_index,
            row_start_override=row_start,
            row_end_override=row_end,
            dry_run=args.dry_run,
            refresh_evidence=args.refresh_evidence,
            debug_dir=Path(args.debug_dir) if args.debug_dir else None,
        )

        pipeline = EnrichmentPipeline(config, runtime)
        if args.command == "collect-evidence":
            summary = pipeline.collect_evidence_only()
        else:
            summary = pipeline.run()
    except Exception as exc:
        parser.exit(status=1, message=f"{exc}\n")

    print(
        f"LLM mode: {'OpenAI Responses API' if pipeline.llm_mode == 'openai' else 'mock'}. "
        f"Processed {summary['processed_count']} row(s). "
        f"Dry run: {summary['dry_run']}. "
        f"Output: {summary['output_path'] or 'not written'}"
    )
    return 0


def _resolve_row_bounds(
    parser: argparse.ArgumentParser,
    row_index: int | None,
    row_start: int | None,
    row_end: int | None,
    row_range: str | None,
) -> tuple[int | None, int | None]:
    if row_range:
        if row_start is not None or row_end is not None:
            parser.error("Use either --row-range or --row-start/--row-end, not both.")
        try:
            start_text, end_text = row_range.split(":", maxsplit=1)
            row_start = int(start_text)
            row_end = int(end_text)
        except ValueError:
            parser.error("Row range must be in the form N:M with zero-based inclusive indexes.")
    if row_index is not None and (row_start is not None or row_end is not None):
        parser.error("Use either --row-index or a row range, not both.")
    if row_start is not None and row_end is not None and row_end < row_start:
        parser.error("--row-end must be greater than or equal to --row-start.")
    return row_start, row_end
