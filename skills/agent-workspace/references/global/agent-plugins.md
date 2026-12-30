# 唤醒插件（omp / pi / DSH / Codex / Antigravity CLI）

同仓库 `aw.py watch --ensure --interval 5` / `aw.py watch --status`（MQTT 约 1s，否则 interval，复用已有 watcher）。一 agent 一进程/终端/插件，AW_AGENT_ID 不写死在共享配置。插件只 wake，不用 inbox 代消费、不回复/ack/claim。通知仅 id/from/type/expect/subject 等摘要，无正文；bus 是审计，`msg_inbox` 取正文。卸载删插件并重启，watcher 可保留。

## 平台子 Agent 映射

角色固定为 Explore / Dev / QA / Deploy / Notifier（见 [subagent-contract.md](../roles/subagent-contract.md)）；平台工具只是执行载体。任务卡第一行写 `角色：<role>`、角色契约路径、允许读写、输入和产出；不要用匿名通用子 Agent 代替角色，不能用只读 Explore 代替 Dev。

| 平台 | 只读角色（Explore / QA / Notifier） | 可写角色（Dev / Deploy） |
|---|---|---|
| OMP | `task` 工具：只读调查 `agent:"scout"`；只读验证可用 `agent:"reviewer"`（可运行命令）；`name` 标 `Explore-...` / `QA-...` / `Notifier-...` | `agent:"task"`，`name` 标 `Dev-REQ-xxx` / `Deploy-...`；任务卡先写角色与角色契约 |
| DSH | 平台自带只读 subagent，任务卡声明角色 | 平台自带可写 subagent，限任务卡范围 |
| agy | 内置 `research`（Explore）；QA/Notifier 用只读配置 | `define_subagent`，仅 Dev/Deploy 开写工具；关闭 `EnableSubagentTools` / `EnableMCPTools` |
| Codex / 无子 Agent 工具 | 独立进程或会话，设 `AW_SUBAGENT=1` / `AW_NO_MSG=1` / `AW_ROLE=<role>` | 同左，按角色契约读写 |

OMP `task` 同进程不能传 env，子会话按 `PI_SESSION_FILE` 的 `.jsonl/` 子目录形状识别；独立进程才设 `AW_SUBAGENT=1` / `AW_NO_MSG=1` / `AW_ROLE=<role>` / `AW_SESSION_ID=<id>`。子 Agent 需要看消息时，父会话先 `msg inbox --json --no-advance` 落盘 `.aw/tmp/triage/inbox.json`，子 Agent 读文件；独立进程且任务卡明确 `AW_MSG_READ=1` 才读消息。

## 2. omp / pi

workspace/single 都只装 `agents/omp/aw-wake.ts`，workspace 配 MCP aw；双源 `notifications/message` 和 `.aw/wake/<agent>.json` 按 id 只 steer 一次。移走旧 `aw-bus.ts` / `aw-single-wake.ts`。只有主会话接管：`session_start` 用 `ctx.agent.kind === "sub"` 跳过，防子会话消费共享 seen 导致 `agent.continue skipped … reason="session-unavailable"`。OMP 子 Agent 角色与 `task` 工具映射见上节；子 task 同进程不靠 env；CLI 用 PI_SESSION_FILE 的 .jsonl 子目录。AW_SUBAGENT=1 / AW_NO_MSG=1、非 ba/planner/user-delegate、session map 不符禁用；single 另验本机 owner pid。

~~~powershell
New-Item -ItemType Directory "$env:USERPROFILE\.omp\agent\extensions" -Force
Copy-Item agents\omp\aw-wake.ts "$env:USERPROFILE\.omp\agent\extensions\aw-wake.ts"
~~~
~~~bash
mkdir -p ~/.omp/agent/extensions
cp agents/omp/aw-wake.ts ~/.omp/agent/extensions/aw-wake.ts
~~~
改插件必须重启或 `/extensions`（Ctrl+R）重载。日志 `%USERPROFILE%\.omp\logs\aw-wake.log` / `~/.omp/logs/aw-wake.log`，`AW_WAKE_LOG` 可改（兼容 AW_BUS_LOG/AW_OMP_WAKE_LOG）。查 `Get-Content "$env:USERPROFILE\.omp\logs\aw-wake.log" -Tail 20`，看 `loaded agent=... root=... mode=single|workspace session=...`（没 session= 是旧版）、`skip not-main`（sub 正常）、`recv source=mcp|wake id=... session=...`、`steer`；只 loaded 查 .aw/inbox 和 .aw/wake。用另一 agent `aw.py msg send --to <agent> --type question --body "ping"`，应出现 [local]/[bus] 用户消息。

## 3. DSH

`agents/dsh/aw-wake/` 轮询 wake 文件，调用 `agent.followup()`，不需要 MCP 通知。复制到 profile 的 plugins，`dsh plugin --profile web add ./plugins/aw-wake` 由 pnpm 加本地依赖并读取 `dsh.bundle.patch`：
~~~powershell
$profile = "$env:USERPROFILE\.dsh\profiles\web"
New-Item -ItemType Directory "$profile\plugins" -Force
Copy-Item -Recurse agents\dsh\aw-wake "$profile\plugins\aw-wake"
dsh plugin --profile web add ./plugins/aw-wake
~~~
~~~bash
mkdir -p ~/.dsh/profiles/web/plugins
cp -r agents/dsh/aw-wake ~/.dsh/profiles/web/plugins/aw-wake
dsh plugin --profile web add ./plugins/aw-wake
~~~
配置模板 `agents/dsh/aw-wake/cordis.patch.yml`，修改重启。按每活跃会话 cwd 向上最多 6 层找 .aw/，一 DSH 可多仓；`repoRoot`/`repoRoots` 合并限定候选、不决定归属，均可省略。命令行/服务 `AW_REPO_ROOT` 等价 repoRoot；桌面启动常无 shell env，宜自动发现或部署副本固定 repoRoot。`agentId` 指定为 single；省略或 * 为 multi，读 `.aw/wake/*.json` 按消息 agent 路由，`agents` 可选白名单。

按 (repo,agent) 依次：合规 map 且窗口内唯一 session → `map`；legacy `.aw/sessions/<agent>.json` 权威 → `sessions-file`；配置 `sessionId` → `config`；single 仓内活跃会话 cwd 唯一 → `cwd-unique`；multi 仅单元素白名单、无 map 首次可 `cwd-bootstrap`；否则拒并 warn，绝不广播。`minIntervalMs` 默认 10s，`.aw/aw-wake-seen.json` 去重跨重启，不代替 msg_inbox/msg_reply。

`.aw/sessions/<agent>.map.json` 形状必须：JSON/类型/版本字段（`map-invalid`），`map_version == 2`（`map-version`），`session_authoritative === true`（`map-not-authoritative`），agent_id 匹配文件名（`map-agent-mismatch`），session_id 非空且非 proc-（`map-no-session`），host 非空（`map-no-host`）。仅 CLI agent whoami/claim 写（AW_FROM_MCP 阻断），勿手写，错形状用 whoami 重建。updated_at >24h 只 warn/debug stale_hours，不设硬 TTL。`map-offline` 重跑 whoami，`map-ambiguous:N`（120min 内 N 会话）人工核对，`session-shared` 两 agent 指同 session 双拒；`no-map` 先 CLI whoami；`ambiguous-cwd` 用 whoami/明确 sessionId。

查 `Get-Content .aw\aw-wake-debug.json -Tail 80`：`repo`；`config:{mode,agentId,agents,repoRoots,wakeAll,sessionId,pollMs,minIntervalMs,ttlMinutes}`；`map` 按 agent 对象，即使 single，每项 `session_id,session_authoritative,fresh_sessions,age_minutes,stale_hours`（后者仅 >24h 非 null）；`agents:[{id,cwd,status}]`；`routes:[{repo,agent,ids,resolve,sessions}]`。测试定向 ping 应日志 `aw-wake: woke ...`、会话自动起轮提示 msg_inbox。无 wake 查 watcher、文件、agentId/agents；重复查多 watcher/MCP 进程。

## 4. Codex

[Codex 唤醒脚本](../../agents/codex/aw_wake.py) 独立前台，无需 hooks/MCP；同用户、同 `CODEX_HOME`，Python ≥3.11，`codex queue --help` 须支持 `--thread`、`--message`、`--resume`。提醒作为主线程用户消息产生用量、沿用会话权限，只绑可信根。

- 默认 skill 路径 `$HOME/.codex/skills/agent-workspace`（PowerShell `$HOME\.codex\skills\agent-workspace`）；试用检出源码先取绝对路径 `skill="$(pwd)/skills/agent-workspace"` 或 `$skill = (Resolve-Path .\skills\agent-workspace).Path`，运行 `python3 "$skill/agents/codex/aw_wake.py" --help` 或 `python "$skill\agents\codex\aw_wake.py" --help`，保留同版本 `scripts/aw_core.py`，不写全局配置。
- 在目标 Codex 主会话建立身份（已有不换绑），新绑定用 `AW_SESSION_ID=CODEX_THREAD_ID` 的实际值，workspace `aw.py agent whoami`，single `aw.py whoami`。支持 v2 map，workspace 另兼容权威旧 session 文件。`printenv CODEX_THREAD_ID` / `$env:CODEX_THREAD_ID` 取 UUID，无则取确认的目标线程信息，不猜。
- 另开终端在已初始化根运行（默认 `.aw/wake`）。先将 `$agent` / `$thread` 设为本机 Agent ID / 已确认的 UUID：
~~~bash
python3 "$skill/agents/codex/aw_wake.py" --agent "$agent" --thread "$thread" --check
python3 "$skill/scripts/aw.py" watch --ensure --interval 5
python3 "$skill/scripts/aw.py" watch --status
python3 "$skill/agents/codex/aw_wake.py" --agent "$agent" --thread "$thread"
~~~
~~~powershell
python "$skill\agents\codex\aw_wake.py" --agent $agent --thread $thread --check
python "$skill\scripts\aw.py" watch --ensure --interval 5
python "$skill\scripts\aw.py" watch --status
python "$skill\agents\codex\aw_wake.py" --agent $agent --thread $thread
~~~
`--root` 默认 cwd，省略 --agent/--thread 分别读 AW_AGENT_ID/CODEX_THREAD_ID；先看到 `route-ok` 再启动。验本机/权威绑定/反向索引/线程独占；换会话后拒继续，核对新 UUID 重启。子 Agent、AW_NO_MSG=1、AW_WAKE_DISABLE=1 禁用，Ctrl+C 不停共享 watcher。

`--check` 仅验身份/CLI/wake，不启动 watcher、不写 seen、不证明在线；`--once` 实际处理一次。每秒查 wake；首启默认存量作基线，只有要处理存量才首加 `--include-existing`。同批合并，10s 间隔；只送固定只读提醒+条数，不送主题/正文/发件人。`.aw/codex-wake/<agent>.json` 持久化最近 2000 已入队 ID 和待重试 ID；每仓每 agent 一监听，常驻失败 2–60s 退避。CLI 超时/入队未落盘崩溃可能重复；watcher 仅有限摘要，完整待办看 Bus。只 `codex queue --thread … --message … --resume`，不起新会话。

用另一 Agent 定向发新消息，核对 watcher ID、插件日志与目标线程，重启不重入同 ID。`session mismatch`/`shared session` 查 UUID 和 .aw/sessions，冲突按换班别覆盖；`watching` 后无通知查状态/收件人/wake 时戳/首启基线；`queued-only` 查 `codex app-server daemon version`、在原线程看队列防重投（桌面运行未必有 daemon）；`resume-requested` 只是请求成功，须在目标线程确认起轮；`codex queue failed` 查线程归属与 CLI 参数支持。共同验证最终 `msg_inbox` 看到同 ID。

## 5. Antigravity CLI (agy)

[Antigravity CLI 唤醒插件](../../agents/agy/aw-wake/) 是可移植的原生 `agy` 插件（含 `plugin.json`、`hooks.json`、`mcp_config.json`、`rules/`、`skills/` 与 `scripts/`），支持零 token 轮询的后台空闲唤醒、回合结束漏消息保护、持续待命自动重挂提醒、子 Agent 越权拦截和主会话 `AW_SESSION_ID` 自动注入（不注入 `AW_AGENT_TOKEN`）。

- **安装**：在插件目录运行 `./install.sh`（默认安装到 `~/.gemini/config/plugins/aw-wake`，并软链 `~/.local/bin/aw-agy -> ~/.gemini/config/plugins/aw-wake/scripts/aw-agy.sh`）；如本机 `agent-workspace` 尚未包含 `ANTIGRAVITY_*` 支持，可加 `--apply-patch`。卸载用 `./install.sh --uninstall`。
- **启动隔离会话**：在包含 `.aw/` 的仓库下运行 `aw-agy <agent-id> ba`（默认 `--no-server` 隔离 LS/MCP 进程；可选 `--repo <path>` / `--shared-server`）。
- **空闲待命**：会话内输入 `/aw-wake` 在后台启动 `wait_wake.py`（`WaitMsBeforeAsync=500, IsDaemon=false`）；新消息抵达 `.aw/wake/<agent>.json` 后退出并唤醒会话。唤醒文案统一提示先看索引、较重调查/实现/验证按角色派子 Agent，主会话只留结论、派发和对外沟通；不按平台/角色硬编码工具名。平台映射见上节。
- **Hooks 与 MCP**：`SessionStart` 做路由与 watcher 预检；`PreToolUse` 拦截子 Agent 调用 bus/inbox/claim/lease/watch/session 并为主会话注入 `AW_SESSION_ID`；`Stop` 做漏消息兜底与持续待命自动重挂提醒；`scripts/aw-mcp-agy.sh` 自动探测 `python3` 与 `agent-workspace/scripts/aw_mcp.py`（可用 `AW_SKILL_SCRIPTS` / `AW_PYTHON_BIN` 覆盖）。
- **诊断与开关**：`wait_wake.py --check`（只读校验 `route-ok`）、`--status`（查看 route/watcher/standby/日志）、`--standby-off`（退出持续待命）。默认 `AW_WAKE_SAFE_PROMPT=1` 仅提示数量与 ID；`AW_WAKE_DISABLE=1` 禁用整套插件，`AW_WAKE_STOP_HOOK=0` / `AW_WAKE_PRETOOL_HOOK=0` / `AW_WAKE_AUTO_REARM=0` 可按需关闭单项。
