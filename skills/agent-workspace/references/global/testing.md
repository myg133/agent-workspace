# 按风险测试

先记计划：最可能坏什么、现有覆盖/复用、每条新增抓什么 bug、不测及理由、fast/related 预计耗时；说不出风险不写。默认预算由 AGENTS.md/测试策略显式覆盖：每任务 ≤3 条、bugfix 1 条红→绿、重构 0；单测 <100ms/条、集成 <5s/条并标 `integration`；setup >20 行或 >3 mock 就升层/放弃；超预算需说明高风险回归并由人确认（>3 条先问）。

- 最便宜的层：纯函数/校验/状态→单测；模块/文件/DB/HTTP→集成；少量关键用户链路→merge/nightly E2E；外部服务→契约/mock 边界，不真连；配置/文档/样式/日志→静检/人工；不值得则标未验证。TDD 可选，算法/并发/资损/权限/回归适合先写。
- 不测第三方/运行时、私有实现、日志/文案/错误格式/CLI help、生成代码/自动迁移/纯 getter/setter、未改代码、跨层重复或覆盖率占位。评审问抓何回归、改前会失败否、是行为还是实现、能否复用/降层、执行与维护成本；答不上删或缩小。
- Dev 实现+1–3 目标/回归测试，跑 fast/related；QA 从 AC 设计风险用例、审有效性、跑 related/授权 full，不替 Dev 补；CI full+E2E 给摘要；BA 在 acceptance 写风险/验证层/自动化。每高风险 AC 至多 1 主路径+必要边界；低风险手工/暂不自动化记理由。
- 目标+related+[原生 lint/类型](dev-standards.md) 通过、无未解释失败即停，不补覆盖率。失败按是否本 diff→实现细节断言→环境/flaky/数据→产品或测试错误分诊。产品错修产品保留测试、测试错修测试不放宽断言；无关标 `pre-existing` 交 owner 不阻塞/不修；同失败两修未成回滚测试、保留功能，用 issue/ADR 记录 TODO，不把 TODO 写进代码。靠 sleep/重试才稳隔离 flaky，不加超时掩盖。

`./scripts/test fast` <60s，`./scripts/test related` <3min，`./scripts/test full` 仅 CI/merge 前/明确要求，最多一次，agent 默认不跑。示例：`pytest -q --tb=short --maxfail=1 tests/unit -k "changed_area"`、`vitest related --run`、`jest --findRelatedTests <changed-files>`、`go test ./pkg/changed/...`；只读失败摘要/相关栈，不贴全日志。预算见 [session-budget.md](session-budget.md)。

full 超 5–10 分钟先找最慢 10 条；DB/网/FS/浏览器标 integration 移出 fast；session fixture 复用临时资源；删重复/实现断言；隔离允许时并行；flaky 单独 job 不挡主线。跟踪三档耗时、测试/生产新增行、测试 token、flaky、交付周期和 [逃逸缺陷](bugs.md) `escaped`；若要覆盖率用 diff coverage（建议 70–80% 起，按风险调整）。
