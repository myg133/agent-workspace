# 通道：本地 inbox + bus + MQTT

Auto 发送：先写 `.aw/inbox/<agent>/<id>.json`（同机即时/离线可读）→ MQTT 实时 → outbox → 空提交 bus push。`refs/heads/bus` 是唯一审计事实/跨机兜底，不是 single 的 `messages/<id>.json` 文件树；按 id 去重，任一层先到可读。bus push 失败留 `.aw/outbox/` 返回 QUEUED，下次 send/inbox 重试；已落 bus 的 outbox 文件自动清理。发送核对 `.aw/bus-cache/ids.txt` 索引与游标后新提交，不重扫全历史；无 remote 写本地 bus，远端收件人报错。

## 配置

本地 `.aw/config.json` 不提交：
~~~json
{
  "transport": {"mode":"auto", "audit_bus":true, "bus":{"enabled":true}},
  "mqtt": {"enabled":true, "host":"broker.example.com", "port":1883, "tls":false,
           "ca_file":"", "username":"", "password_env":"AW_MQTT_PASSWORD",
           "client_id":"", "keepalive":30, "topic_prefix":"aw/v1"},
  "project_id":"p-xxxxxxxxxxxx", "project_alias":"github.com/org/repo"
}
~~~
- 默认不要手设 mode；`auto` 有 broker 实时+审计，否则 bus；连接失败 stderr warn 降级 bus/local，`.aw/transport-state.json` 记录且 60s 内不重试。`mqtt` 失败 exit 1 不降级，仍按 audit_bus=true 写 bus；关 audit_bus 丧失补投/审计。`bus` 不连 MQTT；`local` 只写 inbox。
- 未设 mqtt.host 或 mqtt.enabled=false 不连；TLS 用系统 CA，私有 CA 填 ca_file；空 client_id 自动用 host/pid/随机后缀。公网必 TLS，内网建议认证；ACL 至少限本项目 topic。密码只走 env，不进配置/消息；禁止 token、cookie、内网地址入正文。presence 不泄露路径/token；bus 权限同仓库，禁 force-push。

~~~bash
aw.py transport status [--json]
aw.py transport set --mqtt-host 192.168.1.10 --mqtt-port 1883 --no-mqtt-tls
aw.py transport set --mqtt-host broker.example.com --mqtt-port 8883 --mqtt-tls
aw.py transport set --mqtt-disable
aw.py transport set --mode local
aw.py transport set --reset-project
aw.py transport test
~~~
用 CLI 不手写 JSON；test 发 retained presence。优先 code/ 的 remote，没有 code/ 用根；无 remote 用 `root:<sha>`。scp-like/ssh/https 去用户/密码/协议/.git/默认端口，归一 `github.com/org/repo` 得 `p-<sha256(alias)[:12]>`。set 固定 project_id/project_alias，status --json 可查；remote 变化导致 test/send 拒 MQTT，需 --reset-project。

## MQTT

`<prefix>/<project_id>/agent/<agent>/inbox` / `<prefix>/<project_id>/agent/<agent>/presence`；默认 prefix=aw/v1，agent 是稳定 id。消息 QoS 1、retain=false，字段 `{v:2,project,id,from,to:[...],at,type,expect,subject,body,ref}`（UTC，body ≤2000 字符，ref 例如 path @ sha），正文随 payload 无需回读 bus；to/cc 具名或 all/role:ba 经 active roster 展开并逐一 publish，没名册不能展开。

watcher 订阅 `<prefix>/<project>/agent/+/inbox` 及 `.../presence`；MQTT → 本地 inbox 唤醒主循环 → `--wake-dir .aw/wake` 写 `.aw/wake/<agent>.json` 并执行 --exec；同时 --interval 轮询 bus，新 commit 也可触发。无 MQTT 只轮询。`aw.py watch --ensure --interval 5 --wake-dir .aw/wake` / `aw.py watch --status`。inbox/wait/watch 取 bus 与本地并集。

每 watcher 启动/30s 发布 retained presence：`{agent,role,status,session,host,pid,ts,ttl_s:90}`。退出不续，消费端按 TTL 判 stale；`agent exit` 标 offline 下次发布生效。`aw.py agent presence [--json]` 合并本地 session 和 MQTT 缓存；仅 online+新鲜 ts 主动唤醒，stale/offline 不阻塞发送。
