#!/usr/bin/env bash
set -euo pipefail

usage() {
  cat <<'EOF'
Usage: aw-agy <agent-id> [role] [--repo <path>] [--shared-server] [--no-init-prompt] [-- <agy args...>]

Launch an Antigravity CLI (agy) session bound to an Agent Workspace identity.

Options:
  --repo <path>      Workspace repo root containing .aw/ (default: walk up from $PWD)
  --shared-server    Attach to shared agy server instead of isolated --no-server
  --no-init-prompt   Do not pass the bootstrap -i prompt
  -h, --help         Show this help and exit

Defaults:
  role               ba
  isolation          --no-server (recommended for concurrent BA/Planner terminals)
EOF
}

find_aw_root() {
  local dir="$1"
  dir="$(cd "$dir" 2>/dev/null && pwd -P)" || return 1
  local depth=0
  while [[ "$depth" -lt 8 ]]; do
    if [[ -d "$dir/.aw" ]]; then
      printf '%s\n' "$dir"
      return 0
    fi
    local parent
    parent="$(dirname "$dir")"
    if [[ "$parent" == "$dir" ]]; then
      break
    fi
    dir="$parent"
    depth=$((depth + 1))
  done
  return 1
}

if [[ $# -eq 0 ]]; then
  usage >&2
  exit 2
fi

if [[ "${1:-}" == "-h" || "${1:-}" == "--help" ]]; then
  usage
  exit 0
fi

AGENT_ID=""
ROLE="ba"
ROLE_SET=0
REPO_ARG=""
SHARED_SERVER=0
NO_INIT_PROMPT=0
EXTRA_ARGS=()

while [[ $# -gt 0 ]]; do
  case "$1" in
    -h|--help)
      usage
      exit 0
      ;;
    --repo)
      if [[ $# -lt 2 ]]; then
        echo "aw-agy: --repo requires a path argument" >&2
        exit 2
      fi
      REPO_ARG="$2"
      shift 2
      ;;
    --shared-server)
      SHARED_SERVER=1
      shift
      ;;
    --no-init-prompt)
      NO_INIT_PROMPT=1
      shift
      ;;
    --)
      shift
      EXTRA_ARGS+=("$@")
      break
      ;;
    -*)
      EXTRA_ARGS+=("$1")
      shift
      ;;
    *)
      if [[ -z "$AGENT_ID" ]]; then
        AGENT_ID="$1"
      elif [[ "$ROLE_SET" -eq 0 ]]; then
        ROLE="$1"
        ROLE_SET=1
      else
        EXTRA_ARGS+=("$1")
      fi
      shift
      ;;
  esac
done

if [[ -z "$AGENT_ID" ]]; then
  echo "aw-agy: missing <agent-id>" >&2
  usage >&2
  exit 2
fi

if [[ ! "$AGENT_ID" =~ ^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$ ]]; then
  echo "aw-agy: invalid agent-id '$AGENT_ID'" >&2
  exit 2
fi

START_DIR="${REPO_ARG:-$PWD}"
if ! AW_REPO_ROOT="$(find_aw_root "$START_DIR")"; then
  echo "aw-agy: could not find .aw/ walking up from '$START_DIR'" >&2
  exit 2
fi

AW_AGENT_ID="$AGENT_ID"
AW_ROLE="$ROLE"
export AW_AGENT_ID AW_ROLE AW_REPO_ROOT

TOKEN_FILE="$AW_REPO_ROOT/.aw/${AW_AGENT_ID}.token"
if [[ -z "${AW_AGENT_TOKEN:-}" && -r "$TOKEN_FILE" ]]; then
  AW_AGENT_TOKEN="$(tr -d '\r\n' < "$TOKEN_FILE")"
  export AW_AGENT_TOKEN
fi

AGY_ARGS=()
if [[ "$SHARED_SERVER" -eq 0 ]]; then
  AGY_ARGS+=("--no-server")
fi

SKIP_INIT=0
if [[ "$NO_INIT_PROMPT" -eq 1 ]]; then
  SKIP_INIT=1
else
  for arg in "${EXTRA_ARGS[@]+"${EXTRA_ARGS[@]}"}"; do
    case "$arg" in
      -p|--print|--prompt|-r|--resume|--conversation|-c|--continue|-i|--prompt-interactive)
        SKIP_INIT=1
        break
        ;;
    esac
  done
fi

find_aw_skill_scripts() {
  local candidate=""
  if [[ -n "${AW_SKILL_SCRIPTS:-}" && -f "${AW_SKILL_SCRIPTS}/aw.py" ]]; then
    printf '%s\n' "${AW_SKILL_SCRIPTS}"
    return 0
  fi

  for candidate in \
    "${HOME}/.gemini/config/skills/agent-workspace/scripts" \
    "${HOME}/.codex/skills/agent-workspace/scripts" \
    "${HOME}/.agents/skills/agent-workspace/scripts"; do
    if [[ -f "${candidate}/aw.py" ]]; then
      printf '%s\n' "${candidate}"
      return 0
    fi
  done

  local py_bin=""
  local cmd=""
  local cmd_path=""
  if command -v python3 >/dev/null 2>&1; then
    py_bin="$(command -v python3)"
    for cmd in aw.py aw; do
      if cmd_path="$(command -v "$cmd" 2>/dev/null)"; then
        candidate="$("$py_bin" -c 'import os,sys; print(os.path.dirname(os.path.realpath(sys.argv[1])))' "$cmd_path" 2>/dev/null || true)"
        if [[ -n "$candidate" && -f "${candidate}/aw.py" ]]; then
          printf '%s\n' "${candidate}"
          return 0
        fi
      fi
    done
  fi

  return 1
}

if [[ "$SKIP_INIT" -eq 0 ]]; then
  AW_PY_CMD="aw.py"
  if RESOLVED_SCRIPTS="$(find_aw_skill_scripts 2>/dev/null)"; then
    if [[ -z "${AW_SKILL_SCRIPTS:-}" ]]; then
      AW_SKILL_SCRIPTS="$RESOLVED_SCRIPTS"
      export AW_SKILL_SCRIPTS
    fi
    AW_PY_CMD="python3 ${AW_SKILL_SCRIPTS}/aw.py"
  fi
  INIT_PROMPT="你是本仓库（${AW_REPO_ROOT}）的 ${AW_ROLE}（${AW_AGENT_ID}）。请先执行：1) CLI 绑定当前会话 \`AW_SESSION_ID=\$ANTIGRAVITY_CONVERSATION_ID ${AW_PY_CMD} agent whoami --json\`；2) 确认 watcher 在线（\`${AW_PY_CMD} watch --ensure --interval 5 --wake-dir .aw/wake\`）；3) 运行 \`audit\` 检查工作区状态；完成后汇报当前状态，或按 /aw-wake 启动后台 wait_wake.py 进入持续待命。"
  AGY_ARGS+=("-i" "$INIT_PROMPT")
fi

if [[ ${#EXTRA_ARGS[@]} -gt 0 ]]; then
  AGY_ARGS+=("${EXTRA_ARGS[@]}")
fi

cd "$AW_REPO_ROOT"
exec agy "${AGY_ARGS[@]}"
