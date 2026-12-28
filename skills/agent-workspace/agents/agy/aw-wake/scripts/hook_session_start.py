#!/usr/bin/env python3
"""SessionStart hook for Antigravity CLI aw-wake plugin."""

from __future__ import annotations

import json
import pathlib
import sys

SCRIPT_DIR = pathlib.Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import aw_wake_core as core  # noqa: E402


def emit(obj: dict) -> None:
    sys.stdout.write(json.dumps(obj, ensure_ascii=False))
    sys.stdout.write("\n")


def _emit_user_markdown(markdown: str) -> None:
    emit(
        {
            "injectSteps": [
                {
                    "systemMessage": {
                        "systemMessage": "",
                        "metadata": {"user_markdown": markdown},
                    }
                }
            ]
        }
    )


def main() -> int:
    try:
        payload = core.read_stdin_json()
        conv_id = core.effective_session(str(payload.get("conversationId") or ""))

        disabled, reason = core.is_disabled()
        if disabled:
            core.note(f"session-start skip disabled={reason} session={conv_id or '-'}")
            emit({})
            return 0

        if core.is_subagent(conv_id):
            core.note(f"session-start skip not-main session={conv_id or '-'}")
            emit({})
            return 0

        root = core.find_root(core.hook_start_dirs(payload))
        if root is None:
            emit({})
            return 0

        agent = core.resolve_agent(root, conv_id)
        if not agent:
            core.note(f"session-start skip no-agent root={root} session={conv_id or '-'}")
            known = core.list_known_agents(root)
            hint_agents = f"（检测到可用身份：{', '.join(f'`{a}`' for a in known)}）" if known else ""
            sample = known[0] if known else "<agent-id>"
            _emit_user_markdown(
                f"**aw-wake**：检测到 Agent Workspace（`{root}`），但当前会话未设置 `AW_AGENT_ID`{hint_agents}。\n"
                f"可用 `aw-agy {sample} ba` 启动绑定身份的会话，或设置 `AW_AGENT_ID` 后重开。"
            )
            return 0

        ok, route_err, warnings = core.validate_route(root, agent, conv_id)
        if not ok:
            core.note(f"session-start route-error={route_err} agent={agent} root={root} session={conv_id or '-'}")
            _emit_user_markdown(
                f"**aw-wake**：路由校验失败（`{route_err}`，agent=`{agent}`，root=`{root}`）。\n"
                "已跳过自动唤醒，请检查 `.aw/sessions/` 或运行 `aw.py agent whoami --json` / `wait_wake.py --check`。"
            )
            return 0

        core.ensure_seeded(root, agent)
        mode = "single" if core.is_single(root) else "workspace"
        watcher = core.watcher_status(root)
        core.note(
            f"loaded agent={agent} root={root} mode={mode} session={conv_id or '-'} "
            f"watcher_running={watcher['running']} watcher_stale={watcher['stale']}"
        )

        waiter = SCRIPT_DIR / "wait_wake.py"
        session_arg = f" --session {conv_id}" if conv_id else ""
        parts = [
            f"aw-wake 已激活（agent={agent}, root={root}, mode={mode}, session={conv_id or '-'}）。",
            "Stop 钩子会在每轮结束前自动检查新消息，并在持续待命模式下自动提醒重挂监听。",
            f"如需进入空闲自动唤醒，请使用 /aw-wake 或后台运行: python3 {waiter} --root {root} --agent {agent}{session_arg}",
        ]
        if any(w.startswith("no-session-map") for w in warnings):
            parts.append("提示：尚未绑定权威 session map，请先运行 `aw.py agent whoami --json`（PreToolUse 会自动注入 `AW_SESSION_ID`）。")
        if not watcher["exists"] or not watcher["running"]:
            parts.append("警告：watcher 未运行，请先执行 `aw.py watch --ensure --interval 5 --wake-dir .aw/wake`。")
        elif watcher["stale"]:
            parts.append(f"警告：watcher 状态已陈旧（{watcher['age_seconds']}s 未更新），请检查 `aw.py watch --status`。")

        emit(
            {
                "injectSteps": [
                    {
                        "systemMessage": {
                            "systemMessage": "\n".join(parts),
                        }
                    }
                ]
            }
        )
        return 0
    except Exception as exc:
        core.note(f"session-start error {exc!r}")
        emit({})
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
