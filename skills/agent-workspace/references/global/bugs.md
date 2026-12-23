# 缺陷台账

跨 REQ 发现即登记：workspace `<repo-root>/BA/bugs/`（demand），single `<docs_root>/bugs/`。`buglist.md` 每 bug 一行；`BUG-{三位数字}-{slug}/{bug.md,evidence/}` 存复现、期望/实际、证据、修复与验证。`BUG-001` 起全局递增不复用，BA 查并发冲突。需求只引用 BUG-xxx，不复制，不另建 bug worktree（复用 feature/REQ-xxx 或 hotfix/xxx）。

QA 登记/举证/建议级别状态/复验结论，不直接 commit/push/merge 或改 status.md；BA 落盘、提交带 `关联: BUG-xxx`，独写“未关闭 Bug”/阻塞项；demand 只有 BA session。QA 报告“问题（按严重度）”填 BUG-xxx，无可复现写“无”。模板：`assets/templates/buglist.md.tpl`、`assets/templates/bug.md.tpl`。

- 级别：P0 资损/安全/瘫痪；P1 主流程/关键 AC；P2 普通；P3 轻微。状态：`open / triaged / fixing / verifying / closed / deferred / duplicate / wontfix`。
- 阶段：`pre-merge / post-merge / production`；来源：`QA / CI / Dev / 用户 / 生产`；`pre-existing` 与 diff 无关不计 Dev 返工，`escaped` 为合并后发现，`blocking` 为阻塞合并/发布。
- BA 确认 P0/P1 后记 status.md 阻塞/退回、派 Dev（必要时与 Planner 定优先级）；Dev 原分支修复、提交关联 BUG-xxx，加 1 条回归（[testing.md](testing.md)，不加审计预算）。QA 复验通过建议 closed，失败回 fixing 补证据；BA 提交关闭。P2/P3 可 deferred 但不移出台账。
- 当前 REQ 关联 P0/P1 在 open/triaged/fixing/verifying 时不得已验证或合并；`release/vX.Y.Z` 要求全台账无未关闭 P0/P1。
