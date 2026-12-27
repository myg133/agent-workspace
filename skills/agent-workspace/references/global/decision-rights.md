# 决策权与升级

BA 拥有 REQ：实现/交互细节、AC、切片及约束内选型自决；查 plan/、decisions/、代码/契约/AC 能答就不升级。Planner 定优先级/排期、跨 BA 契约（BA 提案、消费者 ack）和资源冲突；范围/预算归用户，不可逆/对外由 Planner+用户定。

只升级：跨 BA 同契约/模块/环境冲突；插队/砍范围/改里程碑；迁移/公开 API/计费/合规；roadmap/契约/ADR 自相矛盾且无法自裁。其余写 `BA/demands/REQ-xxx/decisions.md`：编号、日期、决策、理由、可逆、复核；BA 随需求提交，Planner 周检不逐条审批。

`type: question` 必带 `proposal`、`impact`（REQ/契约/时间）、`default`、`deadline`；`alternatives` 可选。缺 proposal 只回复“先给方案”。SLA 2 小时或当天结束前；超时按 default 执行并记录，不得因等 Planner 阻塞。事后异议由 Planner 发 `type: decision` + ADR，再调整而非中断当前开发；workspace 团队模式下 `decision` 仅 Planner / user-delegate 可发（BA 用 question 升级）。

每周：`aw.py stats --json | jq '{questions_total, questions_last_7d, questions_per_req, questions_by_req}'`。统计 bus question 按 ref 的 REQ 分组；分母为有 claim、在队列或被问过的 REQ。目标每 REQ <1，7 日趋势下降，等 Planner 阻塞为 0（人工）；超标先修文档/权责。
