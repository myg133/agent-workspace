#!/usr/bin/env bash
set -euo pipefail

resolve_python() {
  if [[ -n "${AW_PYTHON_BIN:-}" && -x "${AW_PYTHON_BIN}" ]]; then
    printf '%s\n' "${AW_PYTHON_BIN}"
    return 0
  fi
  if [[ -x "${HOME}/.pyenv/shims/python3" ]]; then
    printf '%s\n' "${HOME}/.pyenv/shims/python3"
    return 0
  fi
  if command -v python3 >/dev/null 2>&1; then
    command -v python3
    return 0
  fi
  echo "aw-mcp-agy: python3 not found (install Python 3 or set AW_PYTHON_BIN)" >&2
  return 1
}

resolve_real_dir() {
  local python_bin="$1"
  local bin_path="$2"
  "$python_bin" -c 'import os,sys; print(os.path.dirname(os.path.realpath(sys.argv[1])))' "$bin_path" 2>/dev/null || return 1
}

resolve_skill_scripts() {
  local python_bin="$1"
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

  local cmd=""
  local cmd_path=""
  for cmd in aw.py aw; do
    if cmd_path="$(command -v "$cmd" 2>/dev/null)"; then
      candidate="$(resolve_real_dir "$python_bin" "$cmd_path" || true)"
      if [[ -n "$candidate" && -f "${candidate}/aw_mcp.py" ]]; then
        printf '%s\n' "${candidate}"
        return 0
      fi
    fi
  done

  echo "aw-mcp-agy: could not locate agent-workspace scripts/aw_mcp.py. Install the agent-workspace skill under ~/.gemini/config/skills/agent-workspace/ or export AW_SKILL_SCRIPTS." >&2
  return 1
}

PYTHON_BIN="$(resolve_python)"
AW_SKILL_SCRIPTS="$(resolve_skill_scripts "$PYTHON_BIN")"

if [[ -n "${AW_REPO_ROOT:-}" && -d "${AW_REPO_ROOT}" ]]; then
  cd "${AW_REPO_ROOT}"
fi

if [[ -n "${AW_AGENT_ID:-}" && -z "${AW_AGENT_TOKEN:-}" ]]; then
  TOKEN_FILE="$PWD/.aw/${AW_AGENT_ID}.token"
  if [[ -r "$TOKEN_FILE" ]]; then
    AW_AGENT_TOKEN="$(tr -d '\r\n' < "$TOKEN_FILE")"
    export AW_AGENT_TOKEN
  fi
fi

exec "$PYTHON_BIN" "$AW_SKILL_SCRIPTS/aw_mcp.py" --no-notify "$@"
