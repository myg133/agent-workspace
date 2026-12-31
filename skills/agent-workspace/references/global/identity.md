# Agent 身份

身份 `--agent <name>` → `AW_AGENT_ID` → session 反查（见下）→ 终端绑定 → `MISSING_AGENT_ID` exit 2，不可编名。会话 `--session <id>` → `AW_SESSION_ID` → `PI_SESSION_ID`（omp）→ `DSH_SESSION_ID` → `CLAUDE_SESSION_ID` → `proc-<pid>`（`generated`，非稳定）；实际来源记 `.aw/sessions/<agent_id>.json` 的 `session_source`。

`aw.py agent whoami --session <SID> --json`（简写 `aw.py whoami`）可用 `.aw/sessions/by-session/<sha256(session_id)[:16]>.json` 反查，成功为 `resolved_by: session-map`（比绑定优先）。显式身份优先，有冲突保留声明并 warn（ADR-0001 v6 §7）；找不到回正常解析。`proc-*` 不写反向索引。map 协议见 [并发](concurrency.md)。

终端锚点取 `WT_SESSION → TERM_SESSION_ID → TMUX_PANE → SSH_TTY → TTY`。首次 `aw.py --agent pcA-ba-1 agent whoami` 自动绑定，后续 `aw.py agent whoami`；显式 `aw.py agent bind pcA-ba-1` / `aw.py agent bind pcA-ba-2 --force`（显示原绑定）/ `aw.py agent unbind`。一终端一名，未强制不允许换；终端复用保留，.aw 删除后需重绑。CI/服务/管道无锚点用显式 --agent；同终端多 agent 每次 `--agent <name> --no-bind`。

漂移：whoami → 查 `.aw/identities.json` → bind --force → claim list/doctor → `aw.py --agent <错名> claim release REQ-xxx --force`（不删 worktree）。bus 历史不可改，禁 force-push，只清影响。启动 whoami、claim next 隐式校验、Planner/BA 巡检绑定重名；WIP 只看 agent_id，换 session 不释放、换身份不继承（release 或 doctor --repair）。

## 名册和退出

Planner 管 `BA/plan/agents.json`（demand）。`agent_register {"name":"pcA-ba-1","role":"ba"}`；角色 `ba` / `planner` / `user-delegate`；team 自注册 pending 由 Planner `agent_activate`，solo 自注册 active；已注册改角色需 Planner token。`agent_roster` 看名册/会话，`agent_deactivate` 停用。注册只写本地，`agent publish`（MCP `agent_publish`）推 demand 后别机 `git pull --rebase` 才可见。

注册 `--issue-token` 自动生成或 `--token <t>` 指定；一次性打印 `TOKEN <name> <t>`，只存 SHA-256 哈希，值私交对应 agent 不提交。MCP 参数 `token` / env `AW_AGENT_TOKEN`，CLI 全局 `--agent-token <t>`；缺/错 `BAD_TOKEN`，`aw.py agent token <name>` 轮换且旧值立即失效。未开启令牌兼容不校验。

发送到具名必须 active；`all` / `role:ba` 至少一名匹配 active；拒绝会列名，紧急 `--force` 留日志；无 roster 兼容不拦（广播展开仍需名册）。

收工 `aw.py claim release REQ-xxx --remove-worktree` → `aw.py agent exit`（会话 offline、解绑留历史）；`--keep-binding` 保留绑定，`--force` 可带 claim 退出但留死会话由 doctor 收回，不用于换班。`agent deactivate` 是名册停用（不再收消息、随 demand 跨机共享），Planner 每周停用长期闲置身份。
