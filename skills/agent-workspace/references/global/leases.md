# 跨机认领租约

仓库有 origin 且名册有 active Planner、active BA 的团队，BA 先 request，Planner grant，BA 携租约 claim；solo（无 active Planner 或无 remote）直接本机 claim。.aw/claims、queue.json、locks/claims.lock 都是本机；msg report 是异步知会，不保证互斥。

共享 `demand:dispatch/lease-registry.json`：`{version:1,next_fence,leases:[{request_id,req,agent,branch,ttl_s,state,lease_id,fence,requested_at,granted_at,granted_by,expires_at,released_at,release_reason}]}`。`Q-20261223120000-a1b2` 为请求示例，`L-0001-xxxxxx` 为租约；`state = pending/active/released/revoked/expired/denied`。每次 grant 递增 fence；每 REQ/agent/branch 分别最多一个 active。只走 CLI：fetch origin/demand → 系统临时 worktree 重读/重算 → commit → push `HEAD:refs/heads/demand`，非快进重试最多 5 次，多 Planner 竞签只有一个成功，清临时树不动本机 BA/。禁手改 registry/force-push。

~~~bash
aw.py lease request REQ-001 [--branch feature/REQ-001] [--ttl 28800] [--note "..."]
aw.py lease grant REQ-001 [--to pcA-ba-1] [--ttl 28800] [--branch ...] [--note ...]
aw.py lease renew REQ-001 [--ttl 28800]
aw.py lease release REQ-001 [--force] [--note "..."]
aw.py lease list [--all] [--json] [--no-fetch]
aw.py lease show REQ-001 [--json] [--no-fetch]
~~~
- request：BA 写 pending 幂等、发 active Planner `fyi`；grant：Planner 取 --to 或该 REQ 最早 pending（拒其他同 REQ pending），**打印 `LEASED` 前必须校验签发结果（lease_id/REQ/agent/branch/state/fence/expires）并回读 origin/demand 确认远端记录一致**；失败输出 `LEASE_GRANT_INVALID` 或 `LEASE_GRANT_UNVERIFIED` 并 exit 3，不报成功也不发通知。重复 grant 先命中 active `LEASE_HELD` 且不消耗 fence。仅校验通过后发 BA `decision`，确认唤醒（无 MQTT 靠 bus）。只给 user-delegate 报备过或 Planner 已入队的 REQ 签发；BA 转述不算用户授权。Planner 不代领 feature，停滞/到期先 show 再回收。
- renew：owner/Planner 到期前延长，默认 8h；release：owner/Planner，本地 active claim 先释放；`--force` 仅 Planner 回收/撤销。list/show 默认 fetch origin/demand；--no-fetch 读现有本地 remote ref。
- 校验（`_team_requires_lease(root)`）：`claim next --lease <id>`、`claim take REQ-001 --lease <id>`、`claim adopt REQ-001 --lease <id>`。重新 fetch origin/demand，租约必须存在/active/未过期，agent 等当前 AW_AGENT_ID，req 与 branch 一致（默认 feature/<REQ>，adopt 必须一致），不准绕过。
- 拒绝均 exit 3：缺参 `LEASE_REQUIRED`，fetch 失败 `LEASE_FETCH_FAILED`，无 id `LEASE_NOT_FOUND`，非 active/过期 `LEASE_INACTIVE`，不匹配 `LEASE_AGENT_MISMATCH` / `LEASE_REQ_MISMATCH` / `LEASE_BRANCH_MISMATCH`。
- 成功写 `lease_id`、`lease_fence`、`lease_expires_at` 到 `.aw/claims/<REQ>.json` 与新 `feature-meta/manifest.json`，后者加 `lease_granted_by`。结束 `claim release` 同步尽力标 released 再交分支/HEAD；网络失败先本地释放，报 `warn: ... lease 仍占用`，Planner `lease release REQ --force`。
- MCP：`lease_request` / `lease_grant` / `lease_renew` / `lease_release` / `lease_list`；`claim_next` / `claim_take` / `claim_adopt` 参数 `lease`。MCP 仅退出码 0 才标 `ok=true/isError=false`；`lease_grant` 还要求 stdout 为单行合法 `LEASED <L-nnnn-xxxxxx> <REQ> -> <agent> expires=... fence=...`，并校验 lease_id/REQ/agent/expires 可解析且未过期/fence>=1（告警混入/空号/REQ 或目标不符/格式非法/过期/fence<1 判失败；branch/state/远端一致性由 CLI 签发校验与回读确认）。单个 REQ 的历史用 CLI `lease show REQ-001`，或 MCP `lease_list {"all":true}`。

升级：仓库根 `aw.py verify` / `aw.py upgrade` 后补 `BA/dispatch/lease-registry.json`。旧 active claim 无 lease_id 不追补，做完 release；新 claim 立即走租约。先清旧 active 或 Planner 消息确认原 holder 已停/释放再 grant 同 REQ，避免双持有。
