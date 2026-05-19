from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import streamlit as st

from lp_enrichment.ui_commands import (
    CliRunOptions,
    build_cli_command,
    collect_pre_run_validation,
    format_command_for_display,
    resolve_repo_path,
)


REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = Path("config/fast_balanced_config.json")
PITCHBOOK_ENDPOINT = "http://127.0.0.1:9222/json/version"


def main() -> None:
    st.set_page_config(page_title="LP Enrichment Runner", layout="wide")
    st.title("LP Enrichment Runner")
    st.caption("Local browser wrapper for the existing CLI workflow.")

    with st.sidebar:
        st.header("Environment")
        _render_environment_checks()

    configs = _available_configs()
    selected_config = _config_selector(configs)
    config_data = _read_json(REPO_ROOT / selected_config)

    st.subheader("Run Setup")
    command_mode = st.radio(
        "Command",
        ["process", "collect-evidence"],
        horizontal=True,
        help=(
            "process runs the full workflow and writes the enriched spreadsheet. "
            "collect-evidence only gathers/saves evidence JSON files and does not classify or write spreadsheet output."
        ),
    )

    default_input = str(config_data.get("input_path", "")) if config_data else ""
    default_output = str(config_data.get("output_path", "")) if config_data else ""
    input_path = st.text_input("Input spreadsheet path", value=default_input)
    output_path = st.text_input(
        "Output spreadsheet path",
        value=default_output,
        disabled=command_mode == "collect-evidence",
        help="collect-evidence does not write an enriched spreadsheet.",
    )

    row_mode = st.selectbox("Rows to process", ["All rows", "One row index", "Row range", "Exact entity name"])
    entity_name, row_index, row_start, row_end = _row_controls(row_mode)

    left, middle, right = st.columns(3)
    with left:
        refresh_evidence = st.checkbox(
            "Refresh evidence cache",
            value=False,
            help="Ignore existing evidence JSON files and collect fresh evidence for the selected rows.",
        )
    with middle:
        dry_run = st.checkbox(
            "Dry run",
            value=False,
            disabled=command_mode == "collect-evidence",
            help="Run the workflow without writing the enriched spreadsheet output. Useful for smoke tests.",
        )
    with right:
        use_debug_dir = st.checkbox(
            "Write debug artifacts",
            value=bool(config_data.get("debug_dir")) if config_data else False,
            help="Save detailed per-row JSON debug files for audit and troubleshooting.",
        )
    debug_dir = ""
    if use_debug_dir:
        debug_dir = st.text_input("Debug directory", value=str(config_data.get("debug_dir", "logs/debug")) if config_data else "logs/debug")

    options = CliRunOptions(
        command=command_mode,
        config_path=selected_config,
        input_path=_optional_path(input_path),
        output_path=_optional_path(output_path) if command_mode == "process" else None,
        entity_name=entity_name,
        row_index=row_index,
        row_start=row_start,
        row_end=row_end,
        dry_run=dry_run if command_mode == "process" else False,
        refresh_evidence=refresh_evidence,
        debug_dir=_optional_path(debug_dir) if use_debug_dir else None,
    )

    try:
        command = build_cli_command(options)
    except ValueError as exc:
        st.error(str(exc))
        return

    can_run = _render_pre_run_validation(options, config_data)

    st.subheader("Command Preview")
    st.caption("Runs with `UV_PROJECT_ENVIRONMENT=.venv-runner` so stale local `.venv` folders do not affect the handoff.")
    st.code(format_command_for_display(command), language="bash")

    _render_pitchbook_status(config_data)

    st.subheader("Run Output")
    st.caption("When you start the workflow, live CLI output will appear here while the process runs.")

    if st.button("Run workflow", type="primary", disabled=not can_run):
        _run_command(command)
        _render_output_locations(options, config_data)


def _render_environment_checks() -> None:
    uv_path = shutil.which("uv")
    st.write(f"uv: `{uv_path or 'not found'}`")
    st.write(f"Project folder: `{REPO_ROOT}`")
    st.write(f"uv environment: `{os.environ.get('UV_PROJECT_ENVIRONMENT', '.venv-runner')}`")
    env_status = _openai_key_state()[0]
    st.write(f"OpenAI key: {env_status}")
    if not uv_path:
        st.warning("Install uv first, then relaunch this tool.")


def _available_configs() -> list[Path]:
    config_dir = REPO_ROOT / "config"
    configs = sorted(path.relative_to(REPO_ROOT) for path in config_dir.glob("*.json"))
    if DEFAULT_CONFIG not in configs and (REPO_ROOT / DEFAULT_CONFIG).exists():
        configs.insert(0, DEFAULT_CONFIG)
    return configs


def _config_selector(configs: list[Path]) -> Path:
    default_index = configs.index(DEFAULT_CONFIG) if DEFAULT_CONFIG in configs else 0
    selected = st.selectbox(
        "Config file",
        configs,
        index=default_index,
        format_func=str,
        help=(
            "Choose one of the saved JSON run configurations from the repo's config folder. "
            "For normal handoff use, use this dropdown."
        ),
    )
    manual = st.text_input(
        "Config path override",
        value=str(selected),
        help=(
            "Advanced option: type a different config path if it is not listed above. "
            "Leave this matching the dropdown for normal runs."
        ),
    )
    return Path(manual.strip() or str(selected))


def _row_controls(row_mode: str) -> tuple[str | None, int | None, int | None, int | None]:
    if row_mode == "One row index":
        row_index = st.number_input("Zero-based row index", min_value=0, step=1, value=0)
        return None, int(row_index), None, None
    if row_mode == "Row range":
        start, end = st.columns(2)
        with start:
            row_start = st.number_input("Start row", min_value=0, step=1, value=0)
        with end:
            row_end = st.number_input("End row", min_value=0, step=1, value=int(row_start))
        return None, None, int(row_start), int(row_end)
    if row_mode == "Exact entity name":
        entity_name = st.text_input("Entity name")
        return entity_name.strip() or None, None, None, None
    return None, None, None, None


def _render_pitchbook_status(config_data: dict[str, Any]) -> None:
    pitchbook = config_data.get("pitchbook", {}) if isinstance(config_data, dict) else {}
    if not pitchbook.get("enabled", False):
        return
    st.subheader("PitchBook Browser Check")
    st.caption("The UI does not log into PitchBook. It only checks whether the local browser endpoint is reachable.")
    if st.button("Check PitchBook endpoint"):
        ok, message = _check_pitchbook_endpoint()
        if ok:
            st.success(message)
        else:
            st.warning(message)
    st.markdown(
        "- Windows Chrome path usually starts at "
        "`C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe`.\n"
        "- Mac Chrome path usually starts at "
        "`/Applications/Google Chrome.app/Contents/MacOS/Google Chrome`.\n"
        "- Both use remote debugging port `9222`; the dedicated Chrome profile path is OS-specific."
    )


def _render_pre_run_validation(options: CliRunOptions, config_data: dict[str, Any]) -> bool:
    st.subheader("Pre-run Checks")
    openai_status, openai_ready = _openai_key_state()
    validation = collect_pre_run_validation(
        options,
        config_data,
        repo_root=REPO_ROOT,
        openai_key_ready=openai_ready,
    )

    for message in validation.errors:
        st.error(message)
    for message in validation.warnings:
        st.warning(message)

    if not validation.errors and not validation.warnings:
        st.success("Ready to run.")
    elif not validation.errors:
        st.info("Warnings above do not block the run, but they should be reviewed first.")
    else:
        st.info("Fix the blocking errors above before running.")
    st.caption(f"OpenAI key status: {openai_status}")
    return validation.can_run


def _run_command(command: list[str]) -> None:
    output_box = st.empty()
    lines: list[str] = []
    try:
        env = os.environ.copy()
        env.setdefault("UV_PROJECT_ENVIRONMENT", ".venv-runner")
        process = subprocess.Popen(
            command,
            cwd=REPO_ROOT,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
        )
    except OSError as exc:
        st.error(f"Could not start command: {exc}")
        return

    assert process.stdout is not None
    for line in process.stdout:
        lines.append(line.rstrip())
        output_box.code("\n".join(lines[-250:]), language="text")
    exit_code = process.wait()
    if exit_code == 0:
        st.success("Workflow finished successfully.")
    else:
        st.error(f"Workflow exited with code {exit_code}.")


def _render_output_locations(options: CliRunOptions, config_data: dict[str, Any]) -> None:
    st.subheader("Output Locations")
    locations = {
        "Output spreadsheet": options.output_path,
        "Evidence directory": Path(str(config_data.get("evidence_dir", "data/evidence"))),
        "Metrics CSV": Path(str(config_data.get("metrics_path", "data/output/run_metrics.csv"))),
        "Debug directory": options.debug_dir or _optional_path(str(config_data.get("debug_dir", ""))),
        "Latest run log": _latest_run_log(Path(str(config_data.get("log_dir", "logs")))),
    }
    for label, path in locations.items():
        if path is None:
            continue
        resolved = _resolve_repo_path(path)
        st.write(f"{label}: `{resolved}`")
        if resolved.is_file():
            st.download_button(
                f"Download {label.lower()}",
                data=resolved.read_bytes(),
                file_name=resolved.name,
                key=f"download-{label}",
            )


def _read_json(path: Path) -> dict[str, Any]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        st.warning(f"Config file not found: {path}")
    except json.JSONDecodeError as exc:
        st.warning(f"Config file is not valid JSON: {exc}")
    return {}


def _optional_path(value: str | Path | None) -> Path | None:
    if value is None:
        return None
    text = str(value).strip()
    return Path(text) if text else None


def _resolve_repo_path(path: Path) -> Path:
    return resolve_repo_path(path, REPO_ROOT)


def _latest_run_log(log_dir: Path) -> Path | None:
    resolved = _resolve_repo_path(log_dir)
    logs = sorted(resolved.glob("run-*.json"), key=lambda item: item.stat().st_mtime, reverse=True)
    return logs[0] if logs else None


def _check_pitchbook_endpoint() -> tuple[bool, str]:
    try:
        with urllib.request.urlopen(PITCHBOOK_ENDPOINT, timeout=2) as response:
            if response.status == 200:
                return True, "PitchBook browser endpoint is reachable."
            return False, f"PitchBook endpoint returned HTTP {response.status}."
    except urllib.error.URLError as exc:
        return False, f"PitchBook endpoint is not reachable: {exc.reason}"
    except TimeoutError:
        return False, "PitchBook endpoint check timed out."


def _openai_key_state() -> tuple[str, bool]:
    if os.environ.get("OPENAI_API_KEY"):
        return "`OPENAI_API_KEY` is set in the environment", True
    env_path = REPO_ROOT / ".env"
    if not env_path.exists():
        return "not found", False
    for line in env_path.read_text(encoding="utf-8").splitlines():
        key, _, value = line.partition("=")
        if key.strip() == "OPENAI_API_KEY" and value.strip() and "replace-with" not in value:
            return "found in `.env`", True
    return "placeholder or missing in `.env`", False


if __name__ == "__main__":
    sys.exit(main())
