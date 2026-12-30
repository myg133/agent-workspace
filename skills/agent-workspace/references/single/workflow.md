# 单机工作流

[BA](./roles/ba.md) 独占 docs 状态/claim，可兼 [Planner](./roles/planner.md) 不兼 [Dev](./roles/dev.md)/[QA](./roles/qa.md)，人可开独立会话；再小也分开。`aw.py` 看 `agent_id`/`AW_ROLE`、不验进程关系；无 Deploy，走既有部署。

1. 用户指派先 `python scripts/aw.py msg report --subject "用户新任务：REQ-001" --body "来源：用户直接指派；目标：...；优先级：...；预期：..."`；online Planner 优先，否则广播 online（不含自己），`type=fyi`、`expect=none`；是记录，不是 claim 门禁。
2. BA 写 `demands/REQ-xxx/{demand,acceptance,status}.md`，`aw.py queue add REQ-xxx` → `aw.py claim next`，交 worktree/docs/base sha。按角色契约交接；`status.md` 唯一事实：草稿 → 已就绪 → 进行中 → 待验证 → 已验证 → 已完成。Planner 做代码远端（solo 按 [ci-cd.md](../lifecycle/ci-cd.md)），合并后 BA 回收。
3. 子 Agent 先认领则优先 `$env:AW_AGENT_ID='<子 agent id>'` 后 `python scripts/aw.py claim release REQ-001`；或 BA (`$env:AW_AGENT_ID='ba-1'`) 用 `python scripts/aw.py claim release REQ-001 --force`（只放 claim）。孤儿别删：`python scripts/aw.py claim adopt REQ-001 --branch feature/REQ-001` 转给 BA、出队、保留未提交改动、不重建。

## 预算与唤醒
- 风险测试、探索、预检按 [testing.md](../global/testing.md)、[exploration.md](../global/exploration.md)、[task-sizing.md](../global/task-sizing.md) 和角色契约；single 由 Dev 独占代码探索，BA 预检、QA 不重探；首次 compaction 停。
- 主会话 ≤60 轮/8 万上下文，一会话一阶段；探索/文档/status 低成本，复杂实现/关键 review 强模型；每 REQ ≤2–3 子 Agent，调查/实现/验证派对应角色子 Agent（Explore/Dev/QA，任务卡写明角色与角色契约；平台映射见 [agent-plugins.md](../global/agent-plugins.md)），不因无 diff 跳过调查；≤1–2 条便宜命令能结束的可自己做。换班 `aw.py handoff --note "换班" --next-step "..."`；同一 `AW_AGENT_ID` + 显式 `AW_SESSION_ID`，`aw.py whoami`、`aw.py resume`（[session-budget.md](../global/session-budget.md)、[handoff.md](../global/handoff.md)）。
- 本地原子文件，无网络/Git；决策落 docs `decisions.md`；跨机见 [MQTT + bus](mqtt-bus-protocol.md)。`.aw/{inbox/<agent>/<id>.json,msg-read/<agent>.json,wake/<agent>.json,watch-state.json}`；watch 扫未读，仅写 id/from/type/expect 等摘要，`--exec` 拉起进程、`--ensure` 后台、`--status`/`--stop` 管理。
~~~bash
aw.py msg send --to ba-1 --type question --body "这个接口用 v2 吗？"
aw.py msg inbox
aw.py msg ack <id>
aw.py msg wait --timeout 120
aw.py watch --ensure --exec "bash start-agent.sh"
~~~
