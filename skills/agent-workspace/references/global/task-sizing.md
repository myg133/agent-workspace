# 任务预检与开工自检

BA 派角色子 Agent 前定切片/预算，任务卡写角色与角色契约、一个可验证行为、预期文件具体路径/diff 行数与是否跨层、AC 子集、依赖切片/接口/迁移、测试命令/手工验证、轮数/上下文/时间、compaction 上限 1、停/交回条件。任一情况先派 Explore 角色子 Agent，按行为+验证垂直拆（少文件、明确依赖、可独立 commit/review，每片一卡，不按 DB/API/UI 横切）：涉及 3 个以上模块、预期改 8 个以上文件、同时 DB+API+UI、先做迁移/契约/外部服务、AC 超过 3 条且互不相关、说不清改哪/怎么验。

子 Agent 仅几分钟/少量读文件做 3–5 项：任务卡/evidence，`git diff <base_sha>..HEAD`（关键文件未变），入口（文件/符号/路由/测试）存在，测试命令可执行，写入范围明确。通过首次编辑；失败即带检查、实况、拆分建议返回，不重估/重扫/再派/重组切片。

- `EVIDENCE_STALE` 证据与代码不符→BA 补；`TASK_TOO_BIG` 明显超切片预算→BA 拆；`MISSING_ENTRY` 入口缺→BA 核对；`BUDGET_EXCEEDED` 到上限→handoff BA。
- 软/硬：轮 20/30–40；上下文 6–8 万/10 万；分钟 30/45–60；compaction 0/1；首编前读文件 ≤10/>20。50% 报进度/风险，80% 写 handoff，第一次 compaction 停；第二次视为拆分失败，交 BA。

见 [session-budget.md](session-budget.md)、[exploration.md](exploration.md)。
