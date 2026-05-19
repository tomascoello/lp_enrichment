from __future__ import annotations

import os
import shlex
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any


VALID_COMMANDS = {"process", "collect-evidence"}


@dataclass(frozen=True, slots=True)
class CliRunOptions:
    command: str = "process"
    config_path: Path = Path("config/fast_balanced_config.json")
    input_path: Path | None = None
    output_path: Path | None = None
    entity_name: str | None = None
    row_index: int | None = None
    row_start: int | None = None
    row_end: int | None = None
    dry_run: bool = False
    refresh_evidence: bool = False
    debug_dir: Path | None = None


@dataclass(frozen=True, slots=True)
class PreRunValidation:
    errors: list[str]
    warnings: list[str]

    @property
    def can_run(self) -> bool:
        return not self.errors


def build_cli_command(
    options: CliRunOptions,
    *,
    uv_executable: str = "uv",
    cache_dir: Path | str = ".uv-cache",
    python_executable: str = "python",
    main_script: Path | str = "main.py",
) -> list[str]:
    """Build the existing CLI command as an argv list, safe for paths with spaces."""
    _validate_options(options)
    command = [
        uv_executable,
        "--cache-dir",
        str(cache_dir),
        "run",
        python_executable,
        str(main_script),
        options.command,
        "--config",
        str(options.config_path),
    ]
    if options.input_path is not None:
        command.extend(["--input", str(options.input_path)])
    if options.output_path is not None:
        command.extend(["--output", str(options.output_path)])
    if options.entity_name:
        command.extend(["--entity-name", options.entity_name])
    elif options.row_index is not None:
        command.extend(["--row-index", str(options.row_index)])
    elif options.row_start is not None and options.row_end is not None:
        command.extend(["--row-range", f"{options.row_start}:{options.row_end}"])
    else:
        if options.row_start is not None:
            command.extend(["--row-start", str(options.row_start)])
        if options.row_end is not None:
            command.extend(["--row-end", str(options.row_end)])
    if options.dry_run:
        command.append("--dry-run")
    if options.refresh_evidence:
        command.append("--refresh-evidence")
    if options.debug_dir is not None:
        command.extend(["--debug-dir", str(options.debug_dir)])
    return command


def collect_pre_run_validation(
    options: CliRunOptions,
    config_data: dict[str, Any],
    *,
    repo_root: Path,
    openai_key_ready: bool,
) -> PreRunValidation:
    errors: list[str] = []
    warnings: list[str] = []

    config_path = resolve_repo_path(options.config_path, repo_root)
    if not config_path.is_file():
        errors.append(f"Config file not found: {config_path}")

    if options.input_path is None:
        errors.append("Input spreadsheet path is required.")
    else:
        input_path = resolve_repo_path(options.input_path, repo_root)
        if not input_path.is_file():
            errors.append(f"Input spreadsheet not found: {input_path}")

    effective_output = options.output_path or _optional_path_from_config(config_data.get("output_path"))
    if options.command == "process" and effective_output is not None:
        output_parent = resolve_repo_path(effective_output, repo_root).parent
        if not output_parent.exists():
            warnings.append(f"Output folder does not exist yet and will be created by the workflow: {output_parent}")

    debug_dir = options.debug_dir or _optional_path_from_config(config_data.get("debug_dir"))
    if debug_dir is not None:
        debug_parent = resolve_repo_path(debug_dir, repo_root).parent
        if not debug_parent.exists():
            warnings.append(f"Debug parent folder does not exist yet and will be created if debug artifacts are written: {debug_parent}")

    if not openai_key_ready and not bool(config_data.get("use_mock_llm", False)):
        warnings.append(
            "OpenAI API key is missing or still uses the placeholder. Live runs need `.env` with `OPENAI_API_KEY=...`."
        )

    return PreRunValidation(errors=errors, warnings=warnings)


def resolve_repo_path(path: Path, repo_root: Path) -> Path:
    return path if path.is_absolute() else repo_root / path


def build_streamlit_launch_command(
    *,
    uv_executable: str = "uv",
    cache_dir: Path | str = ".uv-cache",
    app_path: Path | str = "src/lp_enrichment/ui_app.py",
) -> list[str]:
    return [
        uv_executable,
        "--cache-dir",
        str(cache_dir),
        "run",
        "streamlit",
        "run",
        str(app_path),
    ]


def format_command_for_display(command: list[str]) -> str:
    if os.name == "nt":
        return subprocess.list2cmdline(command)
    return shlex.join(command)


def _validate_options(options: CliRunOptions) -> None:
    if options.command not in VALID_COMMANDS:
        raise ValueError(f"Unsupported command: {options.command}")
    if not str(options.config_path).strip():
        raise ValueError("A config path is required.")
    row_filters = [
        bool(options.entity_name),
        options.row_index is not None,
        options.row_start is not None or options.row_end is not None,
    ]
    if sum(1 for active in row_filters if active) > 1:
        raise ValueError("Use only one row filter: entity name, row index, or row range.")
    if options.row_index is not None and options.row_index < 0:
        raise ValueError("Row index must be zero or greater.")
    if options.row_start is not None and options.row_start < 0:
        raise ValueError("Row start must be zero or greater.")
    if options.row_end is not None and options.row_end < 0:
        raise ValueError("Row end must be zero or greater.")
    if options.row_start is not None and options.row_end is not None and options.row_end < options.row_start:
        raise ValueError("Row end must be greater than or equal to row start.")


def _optional_path_from_config(value: Any) -> Path | None:
    if not value:
        return None
    text = str(value).strip()
    return Path(text) if text else None
