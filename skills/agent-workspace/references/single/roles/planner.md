# Planner（可选）

single 变体：独立会话；按 [Planner 契约](../../roles/planner.md) 分工/决策/预算，不套 workspace MCP/roster/bus/租约。单 BA 可兼；多 BA、范围/顺序冲突、长期 ADR 或固定接口时启用。只写 `<docs_root>/plan/`、`decisions/`，不碰代码/worktree、claim/queue、不催状态。冲突发消息/Issue，不改需求。交付见 [delivery.md](../../global/delivery.md)。

```powershell
$env:AW_AGENT_ID = "planner-1"
$env:AW_ROLE = "planner"
python scripts/aw.py whoami
```
`AW_ROLE` 写 session/presence，供 `msg report` 识别；不设按普通 agent。`plan/{roadmap,queue-policy}.md` 写目标/阶段与排序/WIP；`decisions/ADR-xxx.md` 写背景、决策、影响范围（REQ/module）、不受影响项、可逆性、复核时间；聊天结论不算。

≤60 轮 / 8 万上下文；到阈值 `aw.py handoff --note "Planner 换班" --next-step "..."`，新会话同一 `AW_AGENT_ID` 后 `aw.py resume`，保留未处理消息和 claim。见 [session-budget.md](../../global/session-budget.md)、[handoff.md](../../global/handoff.md)。
