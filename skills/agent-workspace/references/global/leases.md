# 跨机认领租约（Lease）

## 为什么需要

`.aw/claims`、`.aw/queue.json` 和 `.aw/locks/claims.lock` 都是每台机器自己的文件：

- 同机多个进程可以靠 `claims.lock` 互斥；
- 两台机器之间互相看不到对方的 `.aw`；
- 只靠 bus 报备（`msg report`）是异步通知，两台机器可以同时报备、同时 claim。

团队模式（仓库有 `origin` **且** 名册里有 active Planner、active BA）下，跨机认领必须先拿 Planner 签发的租约：

```text
BA: lease request REQ-001
Planner: lease grant REQ-001
BA: claim next --lease L-0001-xxxxxx
    claim take REQ-001 --lease L-0001-xxxxxx
    claim adopt REQ-001 --lease L-0001-xxxxxx
```

`solo` 模式（没有 active Planner，或没有 remote）不需要租约；直接 `claim`，行为与旧版本一致。

## 共享事实

租约记录在 `demand` 分支：

```text
dispatch/lease-registry.json
```

结构：

```json
{
  "version": 1,
  "next_fence": 3,
  "leases": [
    {
      "request_id": "Q-20261223120000-a1b2",
      "req": "REQ-001",
      "agent": "pcA-ba-1",
      "branch": "feature/REQ-001",
      "ttl_s": 28800,
      "state": "active",
      "lease_id": "L-0002-9f3a1c",
      "fence": 2,
      "requested_at": "2026-12-23T04:00:00Z",
      "granted_at": "2026-12-23T04:00:05Z",
      "granted_by": "pcB-planner-1",
      "expires_at": "2026-12-23T12:00:05Z",
      "released_at": "",
      "release_reason": ""
    }
  ]
}
```

- `state`：`pending` / `active` / `released` / `revoked` / `expired` / `denied`。
- `fence`：每次 grant 递增，写进认领与 `feature-meta/manifest.json`，用于识别过期授权。
- `branch`：租约绑定的分支；`claim adopt` 的分支必须一致。
- 只有一个 active `REQ` 租约、一个 active `agent` 租约、一个 active `branch` 租约。

## 写入与并发

所有写操作都走“fetch `origin/demand` → 临时 worktree 重读 → 改 → commit → push `HEAD:refs/heads/demand`”：

1. 读的都是 `origin/demand` 的最新版本；
2. push 是非快进就重新 fetch、重读、重算，最多 5 次；
3. 冲突检查基于最新共享状态，因此两名 Planner 同时 grant 也只有一个成功；
4. 临时 worktree 在系统临时目录，结束后清理；不碰本机 `BA/` 的未提交修改。

不要手改 `dispatch/lease-registry.json`。不要用 `git push --force` 修租约。

## 命令

```bash
aw.py lease request REQ-001 [--branch feature/REQ-001] [--ttl 28800] [--note "..."]
aw.py lease grant   REQ-001 [--to pcA-ba-1] [--ttl 28800] [--branch ...] [--note ...]
aw.py lease renew   REQ-001 [--ttl 28800]
aw.py lease release REQ-001 [--force] [--note "..."]
aw.py lease list [--all] [--json] [--no-fetch]
aw.py lease show REQ-001 [--json] [--no-fetch]
```

- `lease request`：BA 发起申请，写一条 `pending` 记录，并给 active Planner 发一条 `fyi` 唤醒消息。重复申请幂等返回原记录。
- `lease grant`：Planner 签发。省略 `--to` 时取该 REQ 最早的 `pending` 申请；同 REQ 的其它申请标记 `denied`。签发后给目标 BA 发一条 `decision` 消息，唤醒它去认领。
- `lease renew`：owner 或 Planner 延期。默认 8 小时；到期前必须续租。
- `lease release`：owner 或 Planner 释放；`--force` 由 Planner 回收/撤销。释放前若本机仍有 active claim，需先 `claim release`（除非 `--force`）。
- `lease list` / `lease show`：只读；默认 fetch `origin/demand`，`--no-fetch` 读本地已有的 `origin/demand`。

MCP 工具：`lease_request`、`lease_grant`、`lease_renew`、`lease_release`、`lease_list`、`lease_show`；`claim_next` / `claim_take` / `claim_adopt` 都接受 `lease` 参数。

## 认领校验

`_team_requires_lease(root)` 为真时，`claim next/take/adopt` 必须：

1. 提供 `--lease <id>`；
2. 租约在最新 `origin/demand` 中；
3. `state=active` 且未过期；
4. `agent` 等于当前 `AW_AGENT_ID`；
5. `req` 等于要认领的 REQ；
6. `branch` 与租约绑定分支一致（默认 `feature/<REQ>`）。

校验失败返回业务状态（exit 3）：

| 输出 | 含义 |
|------|------|
| `LEASE_REQUIRED` | 团队模式没有带 `--lease` |
| `LEASE_FETCH_FAILED` | 读不到最新 `origin/demand`；宁可拒绝也不冒险 |
| `LEASE_NOT_FOUND` | 租约 id 不存在 |
| `LEASE_INACTIVE` | 已过期/已释放/已撤销 |
| `LEASE_AGENT_MISMATCH` | 租约不是发给当前 agent |
| `LEASE_REQ_MISMATCH` | 租约绑定的是别的 REQ |
| `LEASE_BRANCH_MISMATCH` | 租约绑定的是别的分支 |

认领成功时：

- `.aw/claims/<REQ>.json` 记录 `lease_id`、`lease_fence`、`lease_expires_at`；
- 新建的 `feature-meta/manifest.json` 同步记录同一组字段与 `lease_granted_by`；
- `claim release` 会尽力把该租约标记为 `released`；若网络失败，局部认领会先释放，输出 `warn: ... lease 仍占用`，由 Planner 用 `lease release REQ --force` 回收。

## Planner 与 BA 的职责

Planner：

- 只签发、续期、回收租约；不领 feature，不代替 BA 认领；
- 一次只给一个 BA 一个 active 租约，保证全局 WIP=1；
- 发 `lease grant` 后确认目标 BA 已收到唤醒（无 MQTT 时靠 bus 轮询）；
- 有 active 租约过期/停滞时先 `lease show` 再回收，不要直接强改 JSON。

BA：

- 跨机认领前 `lease request`，收到 grant 后再 `claim ... --lease`；
- 不在未拿 lease 的情况下用 `--agent`/环境变量绕过校验；代码层会直接拒绝；
- 长期任务在到期前 `lease renew`；
- 完成时先 `claim release`，让租约同步释放；再交分支/HEAD 给 Planner。

## 旧项目升级

升级到带租约的版本后：

1. 先在仓库根跑 `aw.py verify` 或 `aw.py upgrade`，补 `BA/dispatch/lease-registry.json`；
2. 旧的 active claim 没有 `lease_id`，不会被自动补租约；应当按原流程做完并 `claim release`；
3. 新 claim 在团队模式下立即开始要求租约；
4. 若在旧 claim 未结束时给同一 REQ 发 grant，Planner 需要先确认旧 claim 已释放，否则共享租约看不到它，会出现双持有。升级窗口内先清空旧 active claims，或由 Planner 用消息确认旧 holder 已停。
