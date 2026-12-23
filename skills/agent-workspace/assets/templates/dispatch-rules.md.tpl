# 调度规则

## 派单原则

1. 一次只派一个需求给一个 Dev（禁止并行喂同一 worktree）。
2. 派单前若不熟代码 → 先派 Explore 摸底，把 `path:line` 证据放进 briefing。
3. briefing 必须自包含：角色文件路径、需求文档绝对路径、工作区、边界、完成标准。
4. 子 Agent 不共享父会话上下文。

## 角色可派任务

| 角色 | 可派任务 | 不可派 |
|------|---------|--------|
| Explore | 摸底、调用链、风险评估 | 改代码 |
| QA | 生成风险用例、Pre/Post-merge 验证、测试审计 | 修 bug / 补测试 |
| Dev | 实现需求、本地提交、自验 | push / MR / merge、改 status |
| Deploy | 改部署配置、发布、回滚 | 改业务代码 |

## 并发

- 同一仓库活跃 BA ≤ 3；超出改用号段。
- 同一时刻 feature worktree 数 ≤ 6（再多就是需求切得太碎）。
- 有 `origin` 且有 active Planner 时，跨机认领先 `lease request`，Planner `lease grant` 后带 `--lease` 执行 `claim next/take/adopt`；`lease` 到期前续租，完成时随 `claim release` 释放。

## 升级路径

Dev 卡住 > 2 轮 → BA 介入拆需求；需求变更 → 回到 `已评审` 重走门禁。
