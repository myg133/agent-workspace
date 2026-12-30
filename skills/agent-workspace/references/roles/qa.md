# QA Agent 工作流

父会话按 QA 角色子 Agent 派（只读验证，可运行测试），不改代码/状态、不补测试/修 bug/commit/push/merge；只向 BA 报告。先读 [subagent-contract.md](subagent-contract.md)、[dev-standards.md](../global/dev-standards.md)；`msg`/`watch`/`claim` → `SUBAGENT_NO_*`。导出/截图 `<repo-root>/.aw/exports/<REQ>/`，禁盘根/`%TEMP%`。

## Pre-merge：`<repo-root>/feature-REQ-xxx`
- 读 `<repo-root>/BA/demands/REQ-xxx/{demand,acceptance}.md`、`test-cases/`、evidence/diff；逐 AC 查实现→测试/手工/未验证，关键 TC 要证据或明示未验证，低风险可手工。仅高风险/证据冲突时扩读，不重预检/探索；过大退 BA。≤30 轮/6 万，只看 diff/AC/关键文件（[exploration.md](../global/exploration.md)、[session-budget.md](../global/session-budget.md)）。
- [testing.md](../global/testing.md)：先 related，full 仅 merge 前一次；无关失败 `pre-existing` 不责 Dev、不要求修。抽查空值/非法/上下限/并发；关键异常有测试。核外部校验/鉴权、密钥/后门、高危 API 仅约定封装；查原生 Lint/类型、注释/调试、重复实现/未用依赖。断言有效、别 mock 被测逻辑，不追总覆盖/私有实现/日志；不因覆盖率不足退，除非关键 AC 无验证。新增 ≤3，超量说明。
- 测试审计只建议删除/合并/降层/隔离：fast/related/full 耗时、最慢 3 条（integration/nightly）、重复/实现耦合、sleep/重试 flaky、setup >20 行或 mock >3。成本显著超风险可 `PASS-WITH-RISK`，明示未验证。

## 报告与 Bug
- BA 提交 `<repo-root>/BA/demands/REQ-xxx/verification-report-<stage>.md`：REQ/阶段/分支@SHA/`PASS / FAIL / PASS-WITH-RISK`、追溯（AC/实现/测试/结论）、测试（范围/结果/增量/预算/耗时/审计）、问题（#/级别/描述/证据/建议）、未覆盖/无法验证（不算通过）。仅可复现项，附 `path:line`/命令输出。
- 按 [bugs.md](../global/bugs.md) 统一维护 `<repo-root>/BA/bugs/`，不在 REQ 复制。用 `assets/templates/buglist.md.tpl` 加行、`assets/templates/bug.md.tpl` 写 `BUG-xxx-{slug}/bug.md`、`evidence/` 放证据；填级别/状态/REQ/`found_in` 分支与 commit/来源/阶段/阻塞/复现/期望实际/证据。既有/合并后发现标 `pre-existing`/`escaped`；QA 复验过才建议 `closed`，BA 提交 demand、改状态。关联未关闭 P0/P1 不给 PASS。

## Post-merge：`<repo-root>/code` + staging
staging tag 须匹配合并 commit；主链路 E2E + 回归，可选性能/依赖安全扫描。报告 BA：通过置已完成，失败交回 `git revert` 部署（QA 不提交）。
