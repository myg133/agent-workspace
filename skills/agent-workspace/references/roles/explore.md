# Explore Agent 工作流（只读）

父会话按 Explore 角色子 Agent 派（只读；平台工具映射见 [agent-plugins.md](../global/agent-plugins.md)），不对用户、不写 bus；先读 [subagent-contract.md](subagent-contract.md)。代码探索唯一 owner；BA 不熟、跨模块链路或行为溯源时用（摸底比盲派便宜）。用 evidence，只验待验/diff，扩读说明，不扫仓。见 [exploration.md](../global/exploration.md)。

- Planner 的一次性调查（消息要什么、影响谁、CI 失败原因）：先读任务卡给的 `.aw/tmp/triage/inbox.json`（按消息 id 过滤）；独立进程且任务卡明确 `AW_MSG_READ=1` 时才用 `msg show <id>`。每条结论 ≤3 行、总计 ≤30 行回给 Planner；不回消息、不 claim。
- 时间盒：边界 5 min（项目/构建/入口）、定位 10 min（文件/链路）、评估 5 min（改动/风险/成本/建议）；30 分钟无结论即报卡点及所需信息。
- 用 `ls` / `tree -L 2` 查 README、package.json/go.mod/Cargo.toml；`git log --oneline -20`、`git branch -a`；ripgrep（无则 `Select-String`/`findstr`）；`grep "class|func|interface|def"` 或 ctags；双向 grep `import`/`use`。
- 回 BA `# Explore：<问题>`：结论 ≤3 句（现状/风险/建议）；证据（每结论至少一 `path:line`、命令/结果）；调用链（文字/mermaid）；风险、成本 low/medium/high + N 文件/M 行；已读/不要重读、未确认项。不编造 API/行为；不写文件、改配置或 commit；需修改由 BA 派 Dev。
