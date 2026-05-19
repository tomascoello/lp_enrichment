#!/usr/bin/env bash
# Launch the local browser UI for the LP enrichment workflow.
# If macOS will not run this file, open Terminal in this folder and run:
# chmod +x run_app.command

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$SCRIPT_DIR"

if ! command -v uv >/dev/null 2>&1; then
  echo "uv is required to launch this tool."
  echo "Install uv from https://docs.astral.sh/uv/getting-started/installation/ and then run this file again."
  read -r -p "Press Enter to close..."
  exit 1
fi

echo "Launching LP Enrichment Runner..."
echo "Project folder: $SCRIPT_DIR"

export UV_PROJECT_ENVIRONMENT=".venv-runner"
uv --cache-dir .uv-cache run streamlit run src/lp_enrichment/ui_app.py
