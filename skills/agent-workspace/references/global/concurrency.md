# 多 BA 并发（同机同仓库）

WIP=1 只看长期 `agent_id`（[identity](identity.md)），`session_id` 仅审计/存活；换会话保留旧认领标 `superseded`，不重排。`<repo-root>/.aw/` 不入 Git：`locks/claims.lock`（Windows msvcrt.locking / POSIX fcntl.flock，进程退出释放）、`claims/<REQ>.json`（一任务一文件）、`sessions/<agent_id>.json`（pid/session/last_seen）、有序 `queue.json`、释放 `archive/`。不用共享表读改写认领；锁只检查持有/选取/写认领，不做 Git。

## 权威会话映射

本机 v3 契约：`.aw/sessions/<agent>.map.json` 形状 `{agent_id,session_id,session_source,session_authoritative,sessions:[{session_id,source,at}],host,cwd,pid,updated_at,map_version:2}`，唯一权威映射；反向 `.aw/sessions/by-session/<sha256(session_id)[:16]>.json` 字段 `session_id,agent_id,source,updated_at`。只写真会话；`generated`/`mcp` 不定位，`proc-*` 不写反查。session 被另一 agent 占用不覆盖反查，本 map 标 `session_authoritative:false` 并 warn；sessions 留最近 8 条，120 分钟内不同 session 追加并 warn，同 session 60 秒内不重写；写失败只 warn 不改退出码；反查最多 500 条/7 天，清最旧。不跨机同步。

`aw.py agent whoami --session <SID> --json` 按身份优先级（冲突 warn），反查命中 `resolved_by: session-map`；消费方找不到反查按唯一 cwd 回退，不直接拒绝/广播。MCP 进程/配置级身份：DSH 同 profile 共 `AW_AGENT_ID`，多会话须显式 `agent_id` 或每 BA 独立 profile；map 路由不隔离身份。

## claim 与队列

`claim next` 锁内检查 WIP、归档死会话并退回队列、取首个未占 REQ 写 claim；解锁后 `git worktree add feature-REQ-xxx -b feature/REQ-xxx develop`（失败重试 4 次；远端基线遵 [CI/CD](../lifecycle/ci-cd.md)），提交 `feature-meta/manifest.json`。输出字符串分支：`CLAIMED <REQ>` 0；`ALREADY_HOLDING <REQ>`、`TAKEN_BY <agent>`、`QUEUE_EMPTY` 3；`CLAIM_FAILED ...` 1。

`aw.py claim adopt REQ-001 --branch feature/REQ-001` 接管无 claim 的孤儿分支/worktree，不重建或丢未提交改动，移出队列；勿先 `git worktree remove --force` / `git branch -D`。显式 offline 是死会话；否则长驻 `AW_AGENT_PID`（同机）存活或 last_seen 在 claim TTL 内即 alive（默认 30 分钟；registry 巡检另用 120 分钟）。死认领可归档/重排；勿用每次命令的短命 pid。

`active`、`blocked`、`review` 均占 WIP，`claim release` 后才能再领；CLI 只创建 active，无 `claim block` / `claim review`，不要手改 .aw/claims/*.json，Dev 退出不释放 BA claim。编号 `aw.py next-req` 不复用；`aw.py queue add` 手工或 `aw.py queue sync` 扫 `BA/demands/*/status.md` 的已就绪；BA 取队首不挑任务。

`aw.py claim doctor` 只报告，`--repair` 对同人重复 active 留最早、其余归档/重排；死会话或缺 worktree 同样归档/重排；仅报告有树无 claim；空队列有空闲 BA 提醒补需求。

共享 BA/ 禁 `git add -A` / `git add .`；显式路径（如 `git add BA/demands/REQ-003/`），提交带 pathspec：`git commit -m "[BA] REQ-003: 进行中→待验证 [session: ...]" -- BA/demands/REQ-003/`。.git/index.lock fail-fast，捕获后 `git pull --rebase` 重试。

跨机按 [leases.md](leases.md)（BA request → Planner grant → BA claim --lease，renew/release）；msg report 不是锁。无 Planner/remote 用本机锁；single 不跨机 claim；禁复制 .aw、共享盘、手工 --force 绕租约。
