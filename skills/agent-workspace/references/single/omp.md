# omp 唤醒插件

`agents/omp/aw-wake.ts` 读 `<local-root>/.aw/wake/<agent>.json` 和 workspace MCP notification，以 `deliverAs: "steer"` 唤醒；下一轮 `aw.py msg inbox` 取正文。安装后重启：
```powershell
New-Item -ItemType Directory "$env:USERPROFILE\.omp\agent\extensions" -Force
Copy-Item agents\omp\aw-wake.ts "$env:USERPROFILE\.omp\agent\extensions\aw-wake.ts"
```
```bash
mkdir -p ~/.omp/agent/extensions
cp agents/omp/aw-wake.ts ~/.omp/agent/extensions/aw-wake.ts
```
```powershell
$env:AW_AGENT_ID = "ba-1"
$env:AW_SINGLE_ROOT = "D:\proj"
omp
```
`AW_SINGLE_ROOT` 可选，是本地根非 code root；默认从 cwd 向上最多 8 层查 `.aw/config.json`。插件不扫 inbox：`aw.py watch --ensure --interval 5` 写 `.aw/wake/ba-1.json`，插件 steer。Windows watcher/git 用 `CREATE_NO_WINDOW` + `STARTF_USESHOWWINDOW`。

加载写 `.aw/sessions/<agent>.json`（pid/pid_started_at/session），每 30 秒或 `aw.py whoami` 刷 `last_seen`，正常退出 `pid=0`；watcher 管 `.aw/presence/<agent>.json`（online/offline）和 MQTT presence。

一 agent 仅一个权威会话：`.aw/sessions/<agent>.map.json` 的 `session_id` 须匹配 `AW_SESSION_ID`（或 `PI_SESSION_ID`），`session_authoritative=true`；否则 `disabled session-mismatch`。OMP 用 `task` 工具按角色派子 Agent：只读调查 `agent:"scout"`（Explore），只读验证可用 `agent:"reviewer"`（QA），可写实现/发布 `agent:"task"`（Dev/Deploy）；`name` 写 `<Role>-REQ-xxx`，任务卡第一行写角色与角色契约。子会话按 `PI_SESSION_FILE` 自动识别，无需手工设 env；独立进程启动才设 `AW_SUBAGENT=1`、`AW_NO_MSG=1`、`AW_ROLE=dev|qa|explore|deploy`、`AW_SESSION_ID=<子会话 id>`。子标志或 role 非 ba/planner/user-delegate 禁唤醒。每 agent 一插件，不用 watch `--exec`。

日志 `%USERPROFILE%\.omp\logs\aw-wake.log` 或 `~/.omp/logs/aw-wake.log`，`AW_WAKE_LOG` 覆盖（兼容 `AW_OMP_WAKE_LOG`）；应有 `loaded agent=ba-1 root=...`、`recv <id>`、`steer <n>`。
```bash
aw.py msg send --to ba-1 --type question --body "wake test"
Get-Content "$env:USERPROFILE\.omp\logs\aw-wake.log" -Tail 20
aw.py presence
aw.py presence --json
```
应见一条 `[local] 收到 ...`。
