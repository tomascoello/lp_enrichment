from __future__ import annotations

import unittest
from tempfile import TemporaryDirectory
from pathlib import Path

from lp_enrichment.ui_commands import CliRunOptions, build_cli_command, collect_pre_run_validation


class UiCommandTests(unittest.TestCase):
    def test_all_rows_process_command(self) -> None:
        command = build_cli_command(CliRunOptions())
        self.assertEqual(
            command,
            [
                "uv",
                "--cache-dir",
                ".uv-cache",
                "run",
                "python",
                "main.py",
                "process",
                "--config",
                str(Path("config/fast_balanced_config.json")),
            ],
        )

    def test_row_index_command(self) -> None:
        command = build_cli_command(CliRunOptions(row_index=7))
        self.assertIn("--row-index", command)
        self.assertIn("7", command)

    def test_row_range_command(self) -> None:
        command = build_cli_command(CliRunOptions(row_start=10, row_end=25))
        self.assertIn("--row-range", command)
        self.assertIn("10:25", command)

    def test_entity_name_command(self) -> None:
        command = build_cli_command(CliRunOptions(entity_name="North Star Family Office"))
        self.assertIn("--entity-name", command)
        self.assertIn("North Star Family Office", command)

    def test_collect_evidence_command(self) -> None:
        command = build_cli_command(CliRunOptions(command="collect-evidence"))
        self.assertIn("collect-evidence", command)
        self.assertNotIn("process", command[6:])

    def test_dry_run_and_refresh_evidence(self) -> None:
        command = build_cli_command(CliRunOptions(dry_run=True, refresh_evidence=True))
        self.assertIn("--dry-run", command)
        self.assertIn("--refresh-evidence", command)

    def test_debug_directory(self) -> None:
        command = build_cli_command(CliRunOptions(debug_dir=Path("logs/debug")))
        self.assertIn("--debug-dir", command)
        self.assertIn(str(Path("logs/debug")), command)

    def test_paths_with_spaces_remain_single_args(self) -> None:
        command = build_cli_command(
            CliRunOptions(
                input_path=Path("data/input/LP Master List.csv"),
                output_path=Path("data/output/enriched output.csv"),
            )
        )
        self.assertIn(str(Path("data/input/LP Master List.csv")), command)
        self.assertIn(str(Path("data/output/enriched output.csv")), command)

    def test_conflicting_row_filters_raise(self) -> None:
        with self.assertRaises(ValueError):
            build_cli_command(CliRunOptions(entity_name="Example", row_index=1))

    def test_validation_blocks_missing_config(self) -> None:
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            input_path = root / "input.csv"
            input_path.write_text("LP Name,Domain\nExample,example.com\n", encoding="utf-8")
            validation = collect_pre_run_validation(
                CliRunOptions(config_path=Path("missing.json"), input_path=Path("input.csv")),
                {"output_path": "output.csv", "use_mock_llm": True},
                repo_root=root,
                openai_key_ready=False,
            )
        self.assertFalse(validation.can_run)
        self.assertTrue(any("Config file not found" in error for error in validation.errors))

    def test_validation_blocks_missing_input(self) -> None:
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            config_path = root / "config.json"
            config_path.write_text("{}", encoding="utf-8")
            validation = collect_pre_run_validation(
                CliRunOptions(config_path=Path("config.json"), input_path=Path("missing.csv")),
                {"output_path": "output.csv", "use_mock_llm": True},
                repo_root=root,
                openai_key_ready=False,
            )
        self.assertFalse(validation.can_run)
        self.assertTrue(any("Input spreadsheet not found" in error for error in validation.errors))

    def test_validation_warns_for_missing_openai_key_on_live_config(self) -> None:
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            (root / "config.json").write_text("{}", encoding="utf-8")
            (root / "input.csv").write_text("LP Name,Domain\nExample,example.com\n", encoding="utf-8")
            validation = collect_pre_run_validation(
                CliRunOptions(config_path=Path("config.json"), input_path=Path("input.csv")),
                {"output_path": "output.csv", "use_mock_llm": False},
                repo_root=root,
                openai_key_ready=False,
            )
        self.assertTrue(validation.can_run)
        self.assertTrue(any("OpenAI API key" in warning for warning in validation.warnings))


if __name__ == "__main__":
    unittest.main()
