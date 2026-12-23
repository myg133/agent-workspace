# Dev（无状态执行者）

single 变体：先读 [subagent-contract](../../roles/subagent-contract.md)、[Dev 契约](../../roles/dev.md)；独立会话（推荐子 Agent）、一次一进程。只写 `<worktree_root>/REQ-xxx`，只读本 worktree 和 `<docs_root>/demands/REQ-xxx/`；不写 docs/status/claim，不 rebase 他人分支。输入 REQ/base SHA/绝对路径/evidence；返工在原 worktree 用上一版报告 + `return_reason`，Bug 读 `<docs_root>/bugs/`。`CHANGELOG.md` 若有才更新。沿用门禁/报告/Handoff（`feature-meta/verification-report.md`）、立即退出，临时/导出遵 [layout](../layout.md)。

共享：[testing.md](../../global/testing.md)、[dev-standards.md](../../global/dev-standards.md)、[exploration.md](../../global/exploration.md)、[task-sizing.md](../../global/task-sizing.md)、[session-budget.md](../../global/session-budget.md)。
