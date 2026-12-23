# BA（主 Agent）

single 变体：继承 [BA 契约](../../roles/ba.md)（workspace 的 MCP/demand/bus/租约不适用）；在 `<local-root>`，只写 `<docs_root>/demands/`、台账与 solo 的 `plan/`，可读 code/docs/worktree。按 [delivery.md](../../global/delivery.md)。

- `AW_AGENT_ID=ba-1` / `AW_ROLE=ba`；核 `.aw/config.json` 的 `code_root`/`docs_root`，跑 `python scripts/aw.py whoami`、`aw.py claim list`，读 `plan/`/`demands/`。接活报备、队列、认领、换班见 [workflow](../workflow.md)。
- 用 `assets/templates/single/acceptance.md.tpl`；QA 风险用例由 BA 提交，遵 [testing.md](../../global/testing.md)。Explore 的摸底交 Dev（2–3 模块/接口不清先只读），按 [exploration.md](../../global/exploration.md) / [task-sizing.md](../../global/task-sizing.md)。briefing 带绝对 code/worktree/docs/风险用例路径和 base SHA；用 `assets/templates/single/session-card.md.tpl`、`assets/templates/single/exploration-evidence.md.tpl`，最多 2 子 Agent，不让两个 Dev 同写一 worktree。除 `AW_SUBAGENT=1` / `AW_NO_MSG=1` / `AW_ROLE=dev|qa|explore`，给独立 `AW_AGENT_ID`（如 `ba-2-qa`）或至少 `AW_WAKE_DISABLE=1`，不继承父唤醒。结果交父，不改 docs/status/claim。
- QA brief：docs/worktree 路径及 commit、AC/层级、PASS/FAIL/PASS-WITH-RISK + 证据。合并即已完成（Post-merge 可选）；完成/取消放 claim，不手改 `.aw/claims/`。QA 维护、BA 提交 `<docs_root>/bugs/`，遵 [bugs.md](../../global/bugs.md)。
- 只 push docs 状态/台账；远端归 Planner（solo 见 [ci-cd.md](../../lifecycle/ci-cd.md)），外部动作须授权。Pin 禁写 docs 外临时文件；路径见 [layout](../layout.md)。
