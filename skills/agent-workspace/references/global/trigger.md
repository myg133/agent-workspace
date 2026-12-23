# 消息触发

空闲不叫醒模型。非驻留用 watcher+supervisor/插件；常驻优先阻塞 `msg_wait`；客户端不支持长调用才定时轮询。先 `aw.py schema` 查现成工具，勿自造 watchdog/cron 拉 agent。

## watcher（每机每仓库一个）

~~~bash
aw.py watch --interval 5 --json
aw.py watch --interval 5 --exec /path/to/start-agent.sh
aw.py watch --ensure --interval 5 --wake-dir .aw/wake
aw.py watch --ensure --json
aw.py watch --status [--json]
aw.py watch --stop
aw.py doctor
~~~
- 首启 seed 不重放历史；JSON 每行 `{agent,id,from,type,expect}`；`--wake-dir` 写每 agent `.aw/wake/<agent>.json`。配 MQTT 约 1s 实时（status/set/test 见 [transport.md](transport.md)），仍轮询 bus 兜底；未配只 fetch，不调模型。多机各自状态，bus 是交换/审计事实。
- --exec 非阻塞，传 `AW_WAKE_AGENT`（收件人）、`AW_WAKE_MSG_ID`、`AW_WAKE_TYPE`、`AW_WAKE_FROM`。启动脚本按 AW_WAKE_AGENT 路由、未知拒绝 exit 1；同一 agent 加锁去重，注入 AW_AGENT_ID/AW_SESSION_ID，一 agent 一进程，处理完退出。
- 普通开发机首 agent `--ensure`，不要让 agent 跑前台循环。检查 RUNNING，缺才 detach（POSIX setsid、Windows DETACHED_PROCESS + CREATE_BREAKAWAY_FROM_JOB），独立于 agent；首 fetch 6–12s，先写 pid/心跳，ensure 最多等 20s 核 pid。输出 `WATCH_STARTED pid=... wake_dir=...`、并发文件锁使其余 `WATCH_RUNNING pid=...`、失败 `WATCH_START_FAILED` 不留残进程。重启/被杀再 ensure；不自动守护。
- 长驻/容器/沙箱不能 detach 用 supervisor/systemd/launchd/计划任务。Electron/DSH 拒 Job Object breakaway 时普通 detach 随宿主结束，推荐计划任务。Windows watcher+git 用 CREATE_NO_WINDOW；--exec 拉控制台 agent 需脚本自行隐藏。
- `.aw/watch.log` / `.aw/watch.err.log`；`.aw/watch-state.json` 记 pid/心跳/wake_dir：`RUNNING` 存活且新鲜，`STALE` 存活但 >max(60s,6×interval) 无心跳（查日志/重启），`STOPPED` pid 不存在，`UNKNOWN` 未启动。doctor 一行概况。

## 会话端

MCP 只读 wake、发 `notifications/message`（默认开，AW_MCP_NOTIFY=0 关），不另联网/fetch；仅 id/from/type/expect/subject/at 等摘要，无正文。未起 MCP 文件仍在，宿主不转通知为轮次也可 `msg_inbox` / `msg_wait`。watcher 不直接注入已挂起会话；客户端可阻塞等待、插件只读本地 wake、或收消息重启 agent。

`{"tool":"msg_wait","arguments":{"timeout":120,"interval":5}}`；工具超时 ≥ wait timeout，超时 found:false 后决定再等或退出。单 agent 收件箱监听 `AW_AGENT_ID=pcA-ba-1 aw.py msg watch --once --json`（有 0/无 3），与每仓库唤醒器不同；详见 [消息](messaging.md)。已有框架 watchdog 时要么保留为唯一 watcher、要么停掉改 aw.py watch；勿双跑或每 agent 自 fetch/轮询，勿维持空闲模型。
