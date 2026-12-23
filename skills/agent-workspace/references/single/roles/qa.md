# QA（只读验证者）

single 变体：独立会话（推荐子 Agent），先读 [subagent-contract](../../roles/subagent-contract.md)、[QA 契约](../../roles/qa.md)。只读 docs/feature/diff/commit/测试输出，不写仓库/claim。只要求 Pre-merge，Post-merge 可选；核查快速门禁与待补异步验证。报告按通用结构加 docs commit，交 BA 写 `demands/<REQ>/`；截图/临时遵 [layout](../layout.md)。

改用 `<docs_root>/bugs/`，QA 按 `assets/templates/buglist.md.tpl`、`assets/templates/bug.md.tpl` 登记/补证、建议级别状态、复验；BA 落盘提交，门禁见 [bugs.md](../../global/bugs.md)。共享：[dev-standards.md](../../global/dev-standards.md)、[testing.md](../../global/testing.md)、[exploration.md](../../global/exploration.md)、[session-budget.md](../../global/session-budget.md)。
