#!/usr/bin/env python3
"""PreToolUse hook for Antigravity CLI aw-wake plugin.

1. Blocks subagents from calling mutating/bus/session aw.py subcommands.
2. Marks read-only aw.py calls from subagents with AW_SUBAGENT=1 AW_NO_MSG=1.
3. Auto-injects AW_SESSION_ID from ANTIGRAVITY_CONVERSATION_ID for main-session aw.py calls.
   Never injects AW_AGENT_TOKEN into CommandLine to avoid leaking secrets to transcripts.
"""

from __future__ import annotations

import json
import os
import pathlib
import re
import sys

SCRIPT_DIR = pathlib.Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import aw_wake_core as core  # noqa: E402

AW_CMD_RE = re.compile(r"(?:^|[\s;&|()])(?:(?:\S*/)?(?:aw\.py|aw)|(?:\S*/)?\.aw/[A-Za-z0-9._-]+-aw)(?:\s|$)")
SUBAGENT_DENY_RE = re.compile(
    r"(?:\bmsg\s+(?:send|report|inbox|wait|ack|reply|list|pending|watch|flush)\b"
    r"|\bclaim\s+(?:next|take|adopt|release|doctor)\b"
    r"|\blease\s+(?:request|grant|renew|release)\b"
    r"|\bagent\s+(?:handoff|resume|exit|bind|unbind|register|activate|deactivate|publish)\b"
    r"|(?:^|\s)watch(?:\s|$))"
)


def emit(obj: dict) -> None:
    sys.stdout.write(json.dumps(obj, ensure_ascii=False))
    sys.stdout.write("\n")


def main() -> int:
    try:
        if core.is_truthy(os.environ.get("AW_WAKE_DISABLE")) or core.is_falsy(os.environ.get("AW_WAKE_PRETOOL_HOOK")):
            emit({})
            return 0

        payload = core.read_stdin_json()
        tool_call = payload.get("toolCall") if isinstance(payload.get("toolCall"), dict) else {}
        args = tool_call.get("args") if isinstance(tool_call.get("args"), dict) else {}
        cmd = str(args.get("CommandLine") or "")
        if not cmd or not AW_CMD_RE.search(cmd):
            emit({})
            return 0

        root = core.find_root(core.hook_start_dirs(payload))
        if root is None:
            emit({})
            return 0

        conv_id = core.effective_session(str(payload.get("conversationId") or ""))
        if core.is_subagent(conv_id):
            if SUBAGENT_DENY_RE.search(cmd):
                core.note(f"pretool deny subagent root={root} session={conv_id or '-'} cmd={cmd[:160]!r}")
                emit(
                    {
                        "decision": "deny",
                        "reason": (
                            "SUBAGENT_NO_AW: 子 Agent 禁止操作 bus/inbox/claim/lease/watch/session；"
                            "请只执行父 BA 的任务卡并将结果回报父会话。"
                        ),
                    }
                )
                return 0
            if "AW_SUBAGENT=" not in cmd:
                core.note(f"pretool mark-subagent root={root} session={conv_id or '-'}")
                emit(
                    {
                        "decision": "allow",
                        "overwrite": {
                            "CommandLine": f"export AW_SUBAGENT=1 AW_NO_MSG=1; {cmd}",
                        },
                    }
                )
                return 0
            emit({})
            return 0

        if conv_id and "AW_SESSION_ID" not in cmd and "--session" not in cmd:
            core.note(f"pretool inject-session root={root} session={conv_id}")
            emit(
                {
                    "decision": "allow",
                    "overwrite": {
                        "CommandLine": f'export AW_SESSION_ID="${{AW_SESSION_ID:-$ANTIGRAVITY_CONVERSATION_ID}}"; {cmd}',
                    },
                }
            )
            return 0

        emit({})
        return 0
    except Exception as exc:
        core.note(f"pretool error {exc!r}")
        emit({})
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
