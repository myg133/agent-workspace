# 会话换班：agent handoff / resume

工位 `agent_id` 不变，session 换人；claim/WIP、inbox/已读保留，session 文件/map 刷新，新终端用 `agent bind` 或 `--agent`。
1. 停接新任务，盘点 `msg inbox --json --no-advance`、`msg pending --json`。执行 `aw.py agent handoff --note "原因" --next-step "下一步" [--json] [--no-fetch]` 后停旧进程。未完成不 `agent exit --force`（会留死会话）；REQ 结束才 `claim release` → `agent exit`。
2. handoff 收集 bus/inbox 的未读、待 ack/reply，只把 id/类型/主题/状态（无正文）写 `.aw/handoff/<agent_id>.json`；`.aw/sessions/<agent_id>.json` 置 `offline`，清 `.aw/msg-notified/<agent_id>.json`；不改状态、不释放 claim、不推进已读。手工换班也须清通知。
3. 同 `AW_AGENT_ID` 新会话设真实 `AW_SESSION_ID`，先 `agent whoami` 更新 session/map，再 `aw.py agent resume [--json]`。resume 写 `resumed_at` / `resumed_session_id`、再清通知并列 claim、待办、备注、下一步；不消费消息。
4. 用 `msg show` / `msg inbox` 处理后再推进已读，`claim list` 核实，接管 watcher。

常驻的是 watcher+工位，不是模型会话。BA 值班只 triage/claim/派单（默认 ≤20–30 轮）；Dev/QA 每任务短会话，Planner 短会话按需、计划/ADR 写文件。见 [会话预算](session-budget.md)。
