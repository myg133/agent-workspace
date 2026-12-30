# 探索权唯一

一个任务一个代码探索 owner：BA 查业务/需求/AC/文档/接口/契约/依赖/测试名，不深读实现或重画调用链；Planner 只做编排，较重调查交 Explore（与 BA 同约束；消息正文先落盘 `.aw/tmp/triage/inbox.json` 再让 Explore 子 Agent 读；平台映射见 [agent-plugins.md](agent-plugins.md)）；Explore 查路径/调用/风险，不写需求/改代码；Dev 查任务相关实现，不全仓扫；QA 查 diff/AC/风险，不重探架构。BA/Planner 和子 Agent 不深挖同一批代码。

Fresh 子会话不继承对话；任务卡必须给 evidence，先读并只验证待验证/本 diff，扩读先说明理由，先指出与 evidence 的冲突。fork 也明确禁止重探；不替代身份/claim/worktree；无 fork 必交 evidence。

每任务用 `assets/templates/exploration-evidence.md.tpl`，不是项目文档/全量日志：`base_sha`、`explored_by`（owner）、`confirmed`（path:line）、`commands`（及结果）、`assumptions`、`unknowns`、`files_read`、`do_not_reread`。谁探索谁写：BA scope、Explore 代码（BA 转交）、Dev 更新新事实交 QA/下一 Dev、QA 只补验证结论。

仅高风险独立验证（安全/资损/权限/并发）、代码变化（查 diff）、证据不足、跨模块需新调用链，可二次探索；禁止无新风险重复确认、无任务卡扫仓、为独立而重做同一层。度量首编前工具调用、重复读比例、探索轮数、任务 token、返工率；返工率不得随压缩探索上升。见 [session-budget.md](session-budget.md)。
