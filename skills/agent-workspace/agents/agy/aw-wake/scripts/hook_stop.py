#!/usr/bin/env python3
"""Stop hook for Antigravity CLI aw-wake plugin."""

from __future__ import annotations

import json
import os
import pathlib
import sys

SCRIPT_DIR = pathlib.Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import aw_wake_core as core  # noqa: E402

MAX_STOP_CONTINUATIONS = 5


def emit(obj: dict) -> None:
    sys.stdout.write(json.dumps(obj, ensure_ascii=False))
    sys.stdout.write("\n")


def main() -> int:
    try:
        if core.is_falsy(os.environ.get("AW_WAKE_STOP_HOOK")):
            emit({})
            return 0

        payload = core.read_stdin_json()
        conv_id = core.effective_session(str(payload.get("conversationId") or ""))

        disabled, reason = core.is_disabled()
        if disabled:
            core.note(f"stop skip disabled={reason} session={conv_id or '-'}")
            emit({})
            return 0

        if core.is_subagent(conv_id):
            core.note(f"stop skip not-main session={conv_id or '-'}")
            emit({})
            return 0

        term_reason = str(payload.get("terminationReason") or "").strip()
        if term_reason != "NO_TOOL_CALL":
            emit({})
            return 0

        exec_num_raw = payload.get("executionNum", 0)
        try:
            exec_num = int(exec_num_raw)
        except (TypeError, ValueError):
            exec_num = 0
        if exec_num >= MAX_STOP_CONTINUATIONS:
            core.note(f"stop skip max-continuations exec={exec_num} session={conv_id or '-'}")
            emit({})
            return 0

        fully_idle = bool(payload.get("fullyIdle", True))
        continuation_active = bool(payload.get("continuationActive", False))

        root = core.find_root(core.hook_start_dirs(payload))
        if root is None:
            emit({})
            return 0

        agent = core.resolve_agent(root, conv_id)
        if not agent:
            emit({})
            return 0

        ok, route_err, _ = core.validate_route(root, agent, conv_id)
        if not ok:
            core.note(f"stop skip route-error={route_err} agent={agent} root={root} session={conv_id or '-'}")
            emit({})
            return 0

        if core.ensure_seeded(root, agent):
            emit({})
            return 0

        _waiter_pid, waiter_running = core.waiter_alive(root, agent)
        if (not fully_idle) and waiter_running:
            core.note(f"stop skip waiter-running agent={agent} pid={_waiter_pid} session={conv_id or '-'}")
            emit({})
            return 0

        messages = core.stage_new_messages(root, agent)
        standby = core.is_standby_for(root, agent, conv_id)
        if messages:
            ids_list = [str(m.get("id") or "") for m in messages]
            core.commit_pending_messages(root, agent, ids_list)
            ids = ",".join(ids_list)
            core.note(f"hook-continue agent={agent} ids={ids} root={root} session={conv_id or '-'} exec={exec_num}")
            text = core.format_wake_text(agent, root, messages, source_label="local", include_rearm_hint=standby)
            emit({"decision": "continue", "reason": text})
            return 0

        if (
            fully_idle
            and (not continuation_active)
            and (not waiter_running)
            and standby
            and (not core.is_falsy(os.environ.get("AW_WAKE_AUTO_REARM", "1")))
        ):
            waiter = SCRIPT_DIR / "wait_wake.py"
            session_arg = f" --session {conv_id}" if conv_id else ""
            core.note(f"stop-rearm agent={agent} root={root} session={conv_id or '-'}")
            emit(
                {
                    "decision": "continue",
                    "reason": (
                        "aw-wake 仍处于持续待命状态，但后台 wait_wake.py 已退出。"
                        "请立即在后台重新启动（WaitMsBeforeAsync=500, IsDaemon=false）：\n"
                        f"`python3 {waiter} --root {root} --agent {agent}{session_arg}`\n"
                        "然后停止调用其他工具并结束本轮；如需退出待命，请先运行 `--standby-off`。"
                    ),
                }
            )
            return 0

        emit({})
        return 0
    except Exception as exc:
        core.note(f"stop error {exc!r}")
        emit({})
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
