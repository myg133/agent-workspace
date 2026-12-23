# MQTT + Git bus 协议（v0.1）

docs 管需求/验收/status/决策；Git bus 管正文与审计；MQTT 通知/唤醒/presence；`.aw/` 管 inbox/claim/session/outbox。禁止 MQTT 仲裁 claim、retained 正文/任务状态或将 presence 写入 bus。

## 项目与 broker
从代码 remote 自动命名：优先 `origin`，否则首个 remote；识别 scp-like/ssh/https，剥用户名/密码/协议/`.git`、host 小写、略默认端口 22/80/443；无 remote 用 `root:<sha>`。如 `git@github.com:myg133/agent-workspace-single.git` → `github.com/myg133/agent-workspace-single` → `p-<sha256(alias)[:12]>`。写 `project_id`/`project_alias`/`project_source`，勿手填；`aw.py project id`、`aw.py project alias`、`aw.py project check`；连接前检查，不一致拒连。

broker/init 见 [single-profile](single-profile.md)/[setup](setup.md)。`.aw/config.json` 不提交；无 `mqtt.host` 或 `enabled=false` 不连；`tls=false` 仅本地测试；`ca_file` 支持自签 CA；空 `client_id` 由 watcher 生成且 broker 内唯一。`export AW_MQTT_PASSWORD='...'`，秘密不入配置/消息；TLS + 独立凭据/证书；ACL 只订阅自身 inbox/presence、按项目发布；bus 权限同代码库。

## Git bus
代码 orphan `refs/heads/bus`，每次追加 `messages/<id>.json`，唯一 ID；commit 索引 `[aw] <id> <from> -> <to> <type>`。用 `git hash-object` / `commit-tree` / `update-ref`，不碰 worktree；不得 checkout、合入 main/develop、force-push 或删除。正文建议 ≤1 MB，硬上限 8 MB，附件只放链接。
```json
{"id":"a1b2c3d4","from":"planner-1","to":["ba-1"],"type":"question","expect":"reply","subject":"接口版本","body":"这个接口用 v2 吗？","at":"2026-11-16T10:00:00Z","reply_to":null,"docs_repo":"product-docs","docs_ref":"demands/REQ-001/","docs_sha":"<sha>"}
```

## MQTT 通知（QoS 1，retained=false）
```text
aw/v1/{project}/agent/{agent}/inbox
aw/v1/{project}/agent/{agent}/presence
aw/v1/{project}/broadcast
```
`project` 为稳定 ID（非绝对路径），`agent` 为稳定 agent_id，每 agent 一 inbox。
```json
{"v":2,"id":"a1b2c3d4","project":"product-x","from":"planner-1","to":["ba-1"],"type":"question","expect":"reply","subject":"接口版本","at":"2026-11-16T10:00:00Z","bus_sha":"9f8e7d6","body_in_bus":true}
```
`id` 全局唯一，`bus_sha` 指审计记录，`body_in_bus=true` 从 bus 读正文；小消息可带 `body`，仍须 `bus_sha`。发送：ID → 本地 bus commit → MQTT → 异步 bus push（失败入 outbox，可要求 push 成功再 publish）；MQTT 失败由 watcher 补。接收：本地 `seen_ids` 丢重复 → `.aw/inbox/<agent>/<id>.json` → wake → 唤醒 → 按 `bus_sha` 取正文（缺正文且 bus 不可用提示待同步）。不靠 MQTT 顺序/exactly-once/单一存储；ack 走 bus + MQTT。

## Presence（QoS 1，retain=true）
每机一个 watcher 为本地 agent 发布，agent 不直接发。用上方 presence topic。
```json
{"agent":"ba-1","role":"ba","status":"online","session":"session-...","host":"pc-a","pid":12345,"pid_started_at":"2026-11-16T09:00:00Z","ts":"2026-11-16T10:00:00Z","ttl_s":90}
```
`.aw/sessions/<agent>.json`：`agent_id`, `role`, `session_id`, `pid`, `pid_started_at`, `host`, `last_seen`。watcher 每 30 秒核 PID 存在、创建时间一致，失败发 `offline`。`online` = 连接且 ts 新鲜；`stale` = 过 ttl_s 但未收 offline（如 watcher 崩溃）；`offline` = 正常退出/PID 不在/TTL 过期；`unknown` = 未见过。仅 online 且新鲜算在线；stale/unknown 不阻塞发送、不主动唤醒。重启 watcher 扫 session 重新发 online。

transport：`auto / mqtt / bus / local`，vendored paho-mqtt。bus 批量 push/冲突重试、重连细节、watcher TTL 告警、完整多机联调不保证。
