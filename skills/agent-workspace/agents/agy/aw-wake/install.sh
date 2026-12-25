#!/usr/bin/env bash
set -euo pipefail

usage() {
  cat <<'EOF'
Usage: ./install.sh [options]

Install or uninstall the portable aw-wake plugin for Antigravity CLI (agy).

Options:
  --target <dir>    Plugin install directory (default: ~/.gemini/config/plugins/aw-wake)
  --bin-dir <dir>   Directory for the aw-agy symlink (default: ~/.local/bin)
  --apply-patch     Apply patches/agent-workspace-agy-compat.patch if missing
  --skip-tests      Skip running unit tests after installation
  --uninstall       Remove installed plugin directory and aw-agy symlink
  -h, --help        Show this help and exit
EOF
}

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
TARGET="${HOME}/.gemini/config/plugins/aw-wake"
BIN_DIR="${HOME}/.local/bin"
APPLY_PATCH=0
SKIP_TESTS=0
UNINSTALL=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    -h|--help)
      usage
      exit 0
      ;;
    --target)
      [[ $# -ge 2 ]] || { echo "install.sh: --target requires a directory" >&2; exit 2; }
      TARGET="$2"
      shift 2
      ;;
    --bin-dir)
      [[ $# -ge 2 ]] || { echo "install.sh: --bin-dir requires a directory" >&2; exit 2; }
      BIN_DIR="$2"
      shift 2
      ;;
    --apply-patch)
      APPLY_PATCH=1
      shift
      ;;
    --skip-tests)
      SKIP_TESTS=1
      shift
      ;;
    --uninstall)
      UNINSTALL=1
      shift
      ;;
    *)
      echo "install.sh: unknown option '$1'" >&2
      usage >&2
      exit 2
      ;;
  esac
done

realpath_py() {
  python3 -c 'import os,sys; print(os.path.realpath(sys.argv[1]))' "$1"
}

if [[ "$UNINSTALL" -eq 1 ]]; then
  if [[ -L "$BIN_DIR/aw-agy" ]]; then
    rm -f "$BIN_DIR/aw-agy"
    echo "Removed symlink: $BIN_DIR/aw-agy"
  elif [[ -e "$BIN_DIR/aw-agy" ]]; then
    echo "Warning: $BIN_DIR/aw-agy is not a symlink; left untouched." >&2
  fi
  if [[ -d "$TARGET" ]]; then
    rm -rf "$TARGET"
    echo "Removed plugin dir: $TARGET"
  else
    echo "Plugin dir not found: $TARGET"
  fi
  exit 0
fi

if ! command -v python3 >/dev/null 2>&1; then
  echo "install.sh: python3 is required but not found in PATH" >&2
  exit 1
fi

SRC_REAL="$(realpath_py "$SCRIPT_DIR")"
mkdir -p "$(dirname "$TARGET")"
mkdir -p "$TARGET"
DST_REAL="$(realpath_py "$TARGET")"

copy_entry() {
  local name="$1"
  local src="$SRC_REAL/$name"
  local dst="$DST_REAL/$name"
  [[ -e "$src" ]] || return 0
  rm -rf "$dst"
  if [[ -d "$src" ]]; then
    cp -R "$src" "$dst"
    find "$dst" \( -name "__pycache__" -o -name ".DS_Store" \) -exec rm -rf {} + 2>/dev/null || true
  else
    cp "$src" "$dst"
  fi
}

if [[ "$SRC_REAL" == "$DST_REAL" ]]; then
  echo "Source and target are the same directory ($DST_REAL); skipping copy."
else
  echo "Installing aw-wake to $DST_REAL ..."
  for entry in plugin.json hooks.json mcp_config.json README.md install.sh rules skills scripts patches tests; do
    copy_entry "$entry"
  done
fi

chmod +x "$DST_REAL/install.sh" "$DST_REAL/scripts/"*.sh "$DST_REAL/scripts/wait_wake.py" "$DST_REAL/scripts/hook_"*.py

mkdir -p "$BIN_DIR"
ln -sfn "$DST_REAL/scripts/aw-agy.sh" "$BIN_DIR/aw-agy"
echo "Linked launcher: $BIN_DIR/aw-agy -> $DST_REAL/scripts/aw-agy.sh"

case ":${PATH}:" in
  *":${BIN_DIR}:"*) ;;
  *)
    echo "Warning: $BIN_DIR is not in your PATH. Add it to your shell profile, e.g.:" >&2
    echo "  export PATH=\"${BIN_DIR}:\$PATH\"" >&2
    ;;
esac

find_aw_skill_scripts() {
  local candidate=""
  if [[ -n "${AW_SKILL_SCRIPTS:-}" && -f "${AW_SKILL_SCRIPTS}/aw_mcp.py" ]]; then
    printf '%s\n' "${AW_SKILL_SCRIPTS}"
    return 0
  fi
  for candidate in \
    "${HOME}/.gemini/config/skills/agent-workspace/scripts" \
    "${HOME}/.codex/skills/agent-workspace/scripts" \
    "${HOME}/.agents/skills/agent-workspace/scripts"; do
    if [[ -f "${candidate}/aw_mcp.py" ]]; then
      printf '%s\n' "${candidate}"
      return 0
    fi
  done
  local cmd="" cmd_path=""
  for cmd in aw.py aw; do
    if cmd_path="$(command -v "$cmd" 2>/dev/null)"; then
      candidate="$(python3 -c 'import os,sys; print(os.path.dirname(os.path.realpath(sys.argv[1])))' "$cmd_path" 2>/dev/null || true)"
      if [[ -n "$candidate" && -f "${candidate}/aw_mcp.py" ]]; then
        printf '%s\n' "${candidate}"
        return 0
      fi
    fi
  done
  return 1
}

check_and_patch_agent_workspace() {
  local scripts_dir=""
  if ! scripts_dir="$(find_aw_skill_scripts 2>/dev/null)"; then
    echo "Warning: agent-workspace scripts not found (~/.gemini/config/skills/agent-workspace/scripts)." >&2
    echo "         Install agent-workspace skill (2.13.0) or set AW_SKILL_SCRIPTS before using aw MCP." >&2
    return 0
  fi

  local scripts_real=""
  scripts_real="$(realpath_py "$scripts_dir")"
  local missing=()
  local fname=""
  for fname in aw_core.py aw_mcp.py aw_single.py aw_workspace.py; do
    if [[ -f "$scripts_real/$fname" ]]; then
      if ! grep -q "ANTIGRAVITY_" "$scripts_real/$fname"; then
        missing+=("$fname")
      fi
    fi
  done

  if [[ "${#missing[@]}" -eq 0 ]]; then
    echo "OK: agent-workspace at $scripts_real already supports Antigravity session env vars."
    return 0
  fi

  local patch_file="$DST_REAL/patches/agent-workspace-agy-compat.patch"
  # Expected layout: <repo>/skills/agent-workspace/scripts
  local repo_root=""
  repo_root="$(cd "$scripts_real/../../.." 2>/dev/null && pwd -P || true)"

  if [[ "$APPLY_PATCH" -eq 1 ]]; then
    if [[ -n "$repo_root" && -d "$repo_root/skills/agent-workspace/scripts" ]]; then
      if command -v git >/dev/null 2>&1 && git -C "$repo_root" apply --check "$patch_file" >/dev/null 2>&1; then
        git -C "$repo_root" apply "$patch_file"
        echo "Applied compatibility patch to $repo_root"
        return 0
      elif command -v patch >/dev/null 2>&1 && (cd "$repo_root" && patch -p1 --dry-run < "$patch_file" >/dev/null 2>&1); then
        (cd "$repo_root" && patch -p1 < "$patch_file")
        echo "Applied compatibility patch (via patch) to $repo_root"
        return 0
      fi
    fi
    echo "Error: failed to auto-apply $patch_file to $scripts_real (repo_root=$repo_root)." >&2
    echo "       Please review and apply the patch manually." >&2
    return 1
  else
    echo "Warning: agent-workspace at $scripts_real is missing ANTIGRAVITY_* support in: ${missing[*]}" >&2
    echo "         Re-run with --apply-patch, or apply manually:" >&2
    if [[ -n "$repo_root" ]]; then
      echo "           git -C \"$repo_root\" apply \"$patch_file\"" >&2
    else
      echo "           patch -p1 < \"$patch_file\"" >&2
    fi
  fi
}

check_and_patch_agent_workspace

if command -v agy >/dev/null 2>&1; then
  echo "Validating plugin with agy ..."
  agy plugin validate "$DST_REAL"
else
  echo "Note: agy CLI not found in PATH; skipped agy plugin validate."
fi

if [[ "$SKIP_TESTS" -eq 0 ]]; then
  echo "Running unit tests ..."
  python3 -m unittest discover -s "$DST_REAL/tests" -v
fi

echo "Done! Launch a bound session with: aw-agy <agent-id> ba"
