# 调度规则

## 派单原则
一 Dev 一 REQ，禁并写同一 worktree；不熟先派 Explore，附 `path:line`。briefing 自包含：角色、需求文档绝对路径、worktree、边界、完成标准；不共享父上下文。

## 角色可派任务
|角色|可派|禁止|
|---|---|---|
|Explore|摸底、链路、风险|改代码|
|QA|风险用例、Pre/Post-merge、测试审计|修 bug/补测试|
|Dev|实现、本地提交、自验|push/MR/merge、改 status|
|Deploy|配置、发布、回滚|改业务代码|

## 并发
活跃 BA ≤3（超出用号段），feature worktree ≤6。`origin` + active Planner：BA `lease request`、Planner `lease grant`，`claim next/take/adopt --lease`；到期前续，随 `claim release` 释放。

## 升级路径
Dev 卡 >2 轮由 BA 介入拆；需求变更回 `已评审` 重走门禁。
