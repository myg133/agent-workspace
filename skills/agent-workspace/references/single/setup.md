# Setup

需 Python 3.8+ / git，无 pip 包。一次性在本地根初始化（code/docs 已存在）：
```bash
python scripts/aw.py init --root D:/proj --code-root D:/proj/app --docs-root D:/proj/docs --base-branch develop
```
有 broker 时首次 init 加 `--mqtt-host broker.example.com --mqtt-port 8883 --mqtt-username aw --mqtt-ca D:/certs/ca.pem`；无 `--mqtt-host` 仅本地/bus，不尝试连接。配置见 [single-profile](single-profile.md)；密码只用 `AW_MQTT_PASSWORD`（`password_env` 默认该值），不写 `.aw/config.json`/提交。

每进程独立稳定 `AW_AGENT_ID`（不用目录名/共享 MCP 配置，同 ID 不并开）。可选 `AW_SESSION_ID`（缺则 `proc-<pid>`）、`AW_SINGLE_ROOT`（见 [omp](omp.md)）、`AW_ROLE=ba|planner|dev|qa`（session/presence）、`AW_WAKE_DISABLE=1`（子 Agent）、`AW_OMP_WAKE_LOG`（日志覆盖）。

```powershell
$env:AW_AGENT_ID = "ba-1"
$env:AW_SESSION_ID = "session-20261116-ba1"
$env:AW_SINGLE_ROOT = "D:/proj"
$env:AW_ROLE = "ba"
$env:AW_MQTT_PASSWORD = "..." # 仅 MQTT
omp
```
```bash
export AW_AGENT_ID=ba-1 AW_SESSION_ID=session-20261116-ba1 AW_SINGLE_ROOT=/path/to/proj AW_ROLE=ba
export AW_MQTT_PASSWORD='...' # 仅 MQTT
omp
```
Planner 用 `AW_AGENT_ID=planner-1`、`AW_ROLE=planner`。先查项目；不并跑新旧 watcher；omp 插件与 watch `--exec` 二选一。
```bash
python scripts/aw.py whoami
python scripts/aw.py project id
python scripts/aw.py project check
python scripts/aw.py watch --ensure --interval 5
python scripts/aw.py watch --status
python scripts/aw.py presence --json
python scripts/aw.py presence
python scripts/aw.py msg send --to ba-1 --type question --body "ping"
```
omp 应收到 `[local] 收到 ...`。
