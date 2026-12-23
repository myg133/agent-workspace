# 单机 profile

`<local-root>` 非仓库；独立 app/docs，`worktrees/` 与 `.aw/{config.json,claims/,sessions/,queue.json,locks/}` 提供隔离、WIP=1 与审计，不提交 `.aw`。见 [layout](./layout.md)。

## `.aw/config.json`
```json
{
  "profile": "single", "version": 1,
  "code_root": "D:/proj/app", "docs_root": "D:/proj/docs", "base_branch": "develop", "worktree_root": "D:/proj/worktrees",
  "branch_prefix": "feature/", "demand_dir": "demands",
  "project_id": "p-9f8e7d6c5b4a", "project_alias": "github.com/myg133/agent-workspace-single", "project_source": "git:origin",
  "transport": {"mode": "auto", "audit_bus": true, "bus": {"enabled": true, "branch": "bus", "push": true, "poll_seconds": 30}},
  "mqtt": {"enabled": true, "host": "broker.example.com", "port": 8883, "tls": true, "ca_file": "", "username": "", "password_env": "AW_MQTT_PASSWORD", "client_id": "", "keepalive": 30, "topic_prefix": "aw/v1"}
}
```
必填 code_root（Git worktree 根）、docs_root、base_branch、worktree_root（代码仓库外）。branch_prefix/demand_dir 默认如上。MQTT 启用需 enabled/host/port/tls，生产 TLS 必开；空 ca_file 用系统 CA，见 [MQTT 协议](mqtt-bus-protocol.md)。

## 本地契约
- `--agent`/`AW_AGENT_ID` 定 WIP；`AW_SESSION_ID` 可选审计；无真实会话用 `proc-<pid>` / `generated`。`.aw/sessions/<agent>.json`：`agent_id`, `session_id`, `session_source`, `started_at`, `last_seen`；真实会话映射见 [DSH](dsh.md)/[omp](omp.md)。
- `.aw/claims/<REQ>.json` 结构见 `assets/templates/single/claim.json.tpl`；`active` 持有、`released` 归档，无 `blocked`/`review`。claim 内部执行 `git -C <code_root> worktree add -b feature/REQ-001 <worktree_root>/REQ-001 <base_branch>`；分支已存在或路径非对应 worktree 则拒。release 默认只释放，`--remove-worktree` 且干净才删。
- `<docs_root>/<demand_dir>/REQ-001/` 同布局：BA 写 demand/acceptance/status；QA 出风险 `test-cases/`（每 AC ≤1 主路径 + 必要边界，低风险可手工；[testing.md](../global/testing.md)）、维护 bugs，BA 提交。manifest 用 `docs_repo`, `demand_path`, `demand_commit`，禁本机绝对路径。`.aw/queue.json` 项含 `req`, `title`, `added_at`，BA 手加，`queue sync` 不扫 docs。

## CLI
```bash
aw.py --config <path> whoami
aw.py queue add REQ-001 --title "登录"
aw.py queue list
aw.py claim next
aw.py claim take REQ-001
aw.py claim list
aw.py claim release REQ-001 [--remove-worktree]
aw.py claim doctor
aw.py msg send --to ba-1 --type question --body "..."
aw.py msg inbox [--all] [--peek] [--json]
aw.py msg ack <id>
aw.py msg wait [--timeout 120] [--consume]
aw.py watch [--once] [--ensure] [--status] [--stop] [--interval 5] [--exec "<command>"] [--json]
aw.py presence [--json]
aw.py project id
aw.py project alias
aw.py project check
aw.py bus log
aw.py bus show <id>
```
启动见 [setup](setup.md)；`--config` 是全局选项，非 `aw.py init --config <path>`。本地一消息一文件、无共享锁（[workflow](workflow.md)）；`aw.py watch --ensure --exec "bash start-agent.sh"` 带 `AW_WAKE_AGENT`, `AW_WAKE_MSG_ID`, `AW_WAKE_TYPE`, `AW_WAKE_FROM`；宿主读 wake 时不用 `--exec`。

退出 `0` 成功、`2` 配置/参数、`3` 已持有/被占/无队列/未认领、`1` 未预期。无 workspace `demand`/`bus`/`deploy`、audit/verify/upgrade 或跨机 claim（无 `dispatch/lease-registry.json`/`lease`）；可选 Git bus 见 MQTT 协议，非 workspace bus。不代跑 CI，远端按 [ci-cd.md](../lifecycle/ci-cd.md)。
