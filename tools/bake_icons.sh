#!/usr/bin/env bash
# Batch-renders normalized 3D `.glb` models into outlined 2D transparent UI icons
# using Godot 4's SubViewport studio + `tools/img_pipe.py` stroke & manifest pass.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
GODOT_BIN="${GODOT_BIN:-$(command -v godot || echo "$HOME/.local/bin/godot")}"
INPUT_RES="${1:-res://assets/models}"
OUTPUT_DIR="${2:-$REPO_ROOT/assets/icons/baked}"
SIZE="${3:-256}"

TMP_RAW_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_RAW_DIR"' EXIT

if command -v xvfb-run >/dev/null 2>&1 && [[ -z "${DISPLAY:-}" ]]; then
  RUNNER=(xvfb-run -a)
else
  RUNNER=()
fi

"${RUNNER[@]}" "$GODOT_BIN" --audio-driver Dummy --rendering-driver opengl3 --path "$REPO_ROOT" \
  -s res://addons/brewup_assets/icon_baker_cli.gd -- \
  --input "$INPUT_RES" --output "$TMP_RAW_DIR" --size "$SIZE"

python3 "$REPO_ROOT/tools/img_pipe.py" cutout "$TMP_RAW_DIR" "$OUTPUT_DIR" \
  --skip-rembg --size "${SIZE}x${SIZE}" --padding 14 --outline 4 \
  --outline-color "#241812" --not-ai --license "CC0-Procedural-3D-Bake"
