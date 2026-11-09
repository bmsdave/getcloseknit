#!/usr/bin/env bash
# Package Close Knit for OpenAI's Plugins Directory (ChatGPT): an Agent Plugins ZIP with plugin.json,
# mcp.json, the Claude plugin's skills (find-a-home, explore-places: one source) and the logo, then validate it.
# Usage: agents/chatgpt/build-plugin-zip.sh [out.zip] [--mcp]   (--mcp also checks the live /mcp tools)
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
repo="$(cd "$here/../.." && pwd)"
out="$repo/docs/assistants-2026-10/close-knit-chatgpt-plugin.zip"
check_mcp=()
for arg in "$@"; do
  case "$arg" in
    --mcp) check_mcp=(--mcp) ;;
    *) out="$arg" ;;
  esac
done
mkdir -p "$(dirname "$out")"
out="$(cd "$(dirname "$out")" && pwd)/$(basename "$out")"

stage="$(mktemp -d)"
trap 'rm -rf "$stage"' EXIT
cp "$here/plugin/plugin.json" "$here/plugin/mcp.json" "$stage/"
mkdir -p "$stage/skills" "$stage/assets"
cp -R "$repo/agents/claude/plugin/skills/"* "$stage/skills/"
cp "$repo/agents/claude/plugin/.claude-plugin/icon.png" "$stage/assets/logo.png"

rm -f "$out"
# Fixed mtimes so the same sources give the same ZIP.
find "$stage" -exec touch -t 202601010000 {} +
(cd "$stage" && find . -type f ! -name '.DS_Store' | sed 's|^\./||' | LC_ALL=C sort | zip -qX "$out" -@)
uv run --quiet --with jsonschema python -I "$here/validate_plugin.py" "$out" ${check_mcp[@]+"${check_mcp[@]}"}
echo "$out"
