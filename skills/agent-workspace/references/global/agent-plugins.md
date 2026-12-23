# 唤醒插件（omp / pi / DSH / Codex）

watcher 只写 wake 文件；**把“有新消息”变成“模型起一轮”**需要客户端插件。

本仓库提供三个：

| 客户端 | 插件 | 机制 |
|--------|------|------|
| omp / pi | `agents/omp/aw-wake.ts` | 统一插件：MCP notification + wake 文件，按消息 id 去重 |
| DSH | `agents/dsh/aw-wake/` | 轮询 `.aw/wake/<agent>.json`，调用 `agent.followup()` |
| Codex | `agents/codex/aw_wake.py` | 独立监听 wake 文件，通过 `codex queue --thread … --resume` 定向唤醒 |

三者都**只负责叫醒**，不回复、不 ack、不改认领。

## 1. 前置条件

1. 同仓库有 watcher 在跑：

   ```bash
   aw.py watch --ensure --interval 5
   aw.py watch --status
   ```

   配了 MQTT 时 watcher 订阅实时 inbox，wake 延迟约 1 秒；没配时按 `--interval` 轮询 bus，
   插件行为不变。

2. 一个 agent 一个进程 / 终端；`AW_AGENT_ID` 指向当前 agent。
3. omp / pi 还需要配置 MCP `aw`（见 `references/global/mcp.md`）。
4. DSH 的仓库由会话 cwd 自动发现（向上最多 6 层找 `.aw/`）；`repoRoot` / `repoRoots` 可选，只用于限定范围，不是必填。

## 2. omp / pi（统一 aw-wake）

workspace 和 single 共用一个插件：

~~~text
agents/omp/aw-wake.ts
~~~

它同时处理两种来源：

- MCP `notifications/message`（workspace 实时路径）；
- `.aw/wake/<agent>.json`（watcher / single 路径）。

同一消息 id 只 steer 一次；不再需要同时安装 `aw-bus.ts` 和 `aw-single-wake.ts`。

**只有主会话持有唤醒权。** omp 会为同一个进程里的每个子 agent 会话重新执行插件工厂，
`AW_AGENT_ID` 原样继承；如果子会话的实例接管了轮询，它会用共享的 seen 文件把消息标成已读，
再把 steer 打进随后被销毁的子会话，主会话永远收不到唤醒（omp 日志表现为
`agent.continue skipped … reason="session-unavailable"`）。所以插件在 `session_start`
里看 `ctx.agent.kind`：`sub` 直接不安装，`main` 才接管定时器与 MCP 通知。

### 2.1 安装

只复制这一个文件：

**Windows**

~~~powershell
New-Item -ItemType Directory "$env:USERPROFILE\.omp\agent\extensions" -Force
Copy-Item agents\omp\aw-wake.ts "$env:USERPROFILE\.omp\agent\extensions\aw-wake.ts"
~~~

**macOS / Linux**

~~~bash
mkdir -p ~/.omp/agent/extensions
cp agents/omp/aw-wake.ts ~/.omp/agent/extensions/aw-wake.ts
~~~

如果目录里还有旧的：

~~~text
aw-bus.ts
aw-single-wake.ts
~~~

先移走或备份，避免两个插件同时 steer。

omp 没有扩展目录的 watchdog：改完 `aw-wake.ts` 后必须重启会话，或在会话里用
`/extensions`（Ctrl+R）重载，否则进程里跑的仍是旧模块（日志无 `session=` 字段即是旧版）。

### 2.2 日志

默认：

- Windows：`%USERPROFILE%\.omp\logs\aw-wake.log`
- macOS / Linux：`~/.omp/logs/aw-wake.log`

可用 `AW_WAKE_LOG` 改路径；兼容旧 env：`AW_BUS_LOG` / `AW_OMP_WAKE_LOG`。

### 2.3 验证

~~~powershell
Get-Content "$env:USERPROFILE\.omp\logs\aw-wake.log" -Tail 20
~~~

应看到：

~~~text
loaded agent=... root=... mode=single|workspace session=<主会话 id>
skip not-main agent=... kind=sub name=<子 agent>
recv source=mcp|wake id=... session=<主会话 id>
steer ...
~~~

`skip not-main` 是正常日志：那是子 agent 会话，不拿唤醒权。

然后从另一个 agent 发消息：

~~~powershell
aw.py msg send --to <agent> --type question --body "ping"
~~~

omp 会话应出现一条 `[local]` 或 `[bus]` 用户消息。

### 2.4 注意

- 一个 agent 只装一个唤醒插件；
- 插件同时监听 MCP 通知与 wake 文件，按 id 去重；
- `AW_SUBAGENT=1` / `AW_NO_MSG=1` / role 不是 ba 或 planner / session map 不一致时禁用；
- omp 的 `task` 子 agent 与父会话同进程，env 不会带 `AW_SUBAGENT`：插件改用 `ctx.agent.kind === "sub"`，
  CLI 侧改用 `PI_SESSION_FILE` 是否落在 `*.jsonl` 目录下判定（见 `references/global/messaging.md`）；
- single 模式额外检查本机 owner pid；
- 如果日志只有 `loaded` 没有 `recv`，先查消息是否真的进入 `.aw/inbox` 和 `.aw/wake`；
- 旧插件 `aw-bus.ts` / `aw-single-wake.ts` 不再安装。

## 3. DSH

DSH 插件**不需要 MCP 通知**，直接读 wake 文件。

### 3.1 安装

把 `agents/dsh/aw-wake` 复制到 profile 的 plugins 目录：

**Windows**

```powershell
$profile = "$env:USERPROFILE\.dsh\profiles\web"
New-Item -ItemType Directory "$profile\plugins" -Force
Copy-Item -Recurse agents\dsh\aw-wake "$profile\plugins\aw-wake"
dsh plugin --profile web add ./plugins/aw-wake
```

**macOS / Linux**

```bash
mkdir -p ~/.dsh/profiles/web/plugins
cp -r agents/dsh/aw-wake ~/.dsh/profiles/web/plugins/aw-wake
dsh plugin --profile web add ./plugins/aw-wake
```

`dsh plugin` 只是把参数转发给 profile 里的 pnpm；它会把本地包加入依赖，
并读取包里的 `dsh.bundle.patch`。

### 3.2 启动环境与仓库发现

**不需要先设 `AW_REPO_ROOT`，`repoRoot` 可省略。** 插件从每个活跃会话的 cwd 自动发现仓库：
向上最多 6 层查找 `.aw/` 目录，命中即仓库根。因此：

- 会话开在 `<repo>/code` 这类子目录，也能归到 `<repo>` 根；
- 一台 DSH 可以同时服务多个 workspace，**不需要每个仓库起一个实例**；
- `repoRoot` / `repoRoots` 只用于**限定监听范围**，不是必填。

插件配置（模板见 `agents/dsh/aw-wake/cordis.patch.yml`）：

```yaml
# repoRoot / repoRoots 可省略；省略 = 按会话 cwd 自动发现
# repoRoot: D:/proj/my-project
# repoRoots:
#   - D:/proj/a
#   - D:/proj/b

# 单 agent：填 agentId
# agentId: pcA-ba-1
# 多 agent：不填 agentId（或填 "*"），可选 agents 白名单
# agents: [pcA-ba-1, pcA-ba-2]
```

- `repoRoot`：固定一个仓库（单仓库部署时用）；
- `repoRoots`：数组，限定多个仓库；和 `repoRoot` 可同时出现，合并成监听范围；
- 不写 `repoRoot` / `repoRoots`：自动发现，适合一台 DSH 服务多个仓库；
- `agentId` 可选：填了是 **single** 模式；不填 / `*` 是 **multi** 模式，
  监听 `.aw/wake/*.json` 并按每条消息自带的 `agent` 字段路由；
- `agents` 可选白名单，限制 multi 模式只处理列出的收件人；
- 命令行 / 服务启动可用 `AW_REPO_ROOT` 注入 `repoRoot`；它仍可选，等价于在配置里写 `repoRoot`；
- 改完重启 DSH。

> **桌面版 DSH**：从开始菜单启动通常拿不到 shell 环境变量。
> 桌面用户建议**不写 `repoRoot`**，让插件自动发现；或在部署副本里直接写死 `repoRoot`。
> `env` 模板适合命令行 / 服务方式启动。

### 3.2.1 会话解析顺序

按 `(repo, agent)` 解析，绝不广播：

1. `<repo>/.aw/sessions/<agent>.map.json` 通过形状校验，且 TTL 内只有一个 session id → `map`
2. legacy `<repo>/.aw/sessions/<agent>.json` 且 `session_authoritative === true` → `sessions-file`
3. 配置里的 `sessionId`（pin）→ `config`
4. **single** 模式（写了 `agentId`）：cwd 唯一命中该仓库内一个活跃会话 → `cwd-unique`
5. **multi** 模式 + `agents` 白名单只有一项：允许一次 `cwd-bootstrap`（首次还没有 map 时）
6. 其余一律拒绝并 warn

**仓库归属来自会话 cwd，不是来自配置。** `repoRoot` / `repoRoots` 只裁剪候选范围。

### 3.2.2 map 的形状校验与陈旧提示

消费方读 `.aw/sessions/<agent>.map.json` 前**必须**先做形状校验，任一不满足即拒绝并按原因记录：

| 校验 | 失败 reason |
|------|-------------|
| JSON 可解析、字段类型正确、`map_version` 存在 | `map-invalid` |
| `map_version == 2` | `map-version` |
| `session_authoritative === true` | `map-not-authoritative` |
| `agent_id` 与文件名 `<agent>` 一致 | `map-agent-mismatch` |
| `session_id` 非空且不以 `proc-` 开头 | `map-no-session` |
| `host` 非空 | `map-no-host` |

**手写 map 的问题**：没有 `aw.py` 的 60 秒节流，也没有后续刷新；形状即使正确，也可能很快变陈旧。
map 只能由 CLI 的 `agent whoami` / `claim` 写；MCP 调用被 `AW_FROM_MCP` 挡住，写不了 map。
这是设计，不是缺陷。

**陈旧策略**：不设硬 TTL。`updated_at` 超过 24 小时只在 debug 写 `stale_hours` 并 warn，**不拒绝**。
真实陈旧由 `map-offline`（目标会话不存在）和 session id 变化覆盖；硬 TTL 会误伤安静会话。

### 3.3 验证

```powershell
Get-Content .aw\aw-wake-debug.json -Tail 80
```

`aw-wake-debug.json` 现在包含：

- `repo`：该 debug 文件对应的仓库根；
- `config`：`mode` / `agentId` / `agents` / `repoRoots` / `wakeAll` /
  `sessionId` / `pollMs` / `minIntervalMs` / `ttlMinutes`；
- `map`：**按 agent 分组的对象**（即使 single 模式也是对象），每项包含
  `session_id` / `session_authoritative` / `fresh_sessions` / `age_minutes` / `stale_hours`；
  `age_minutes` 为 map 距今分钟数；`stale_hours` 仅在超过 24 小时时非 null，只提示不拒绝；
- `agents`：该仓库内的活跃会话，字段 `id` / `cwd` / `status`；
- `routes`：每条消息的 `repo` / `agent` / `ids` / `resolve` / `sessions`。

DSH 日志里应出现 `aw-wake: woke ...`。

发消息：

```powershell
AW_AGENT_ID=pcB-ba-1 aw.py msg send --to pcA-ba-1 --type question --body "ping"
```

DSH 会话应自动开始一轮并提示用 `msg_inbox` 取正文。

### 3.4 注意

- 插件优先用 map/legacy/config 定位会话；multi 模式默认不做 cwd 猜测；
  single 模式才允许唯一 cwd 兜底；多个会话同 cwd 时放弃唤醒，不广播；
- `seen` 状态在 `.aw/aw-wake-seen.json`，重启不重放；
- `minIntervalMs` 默认 10 秒，避免消息 burst 反复打扰；
- 只 wake，不代替 `msg_inbox` / `msg_reply`。

## 4. Codex

[Codex 唤醒脚本](../../agents/codex/aw_wake.py) 是一个独立的前台进程，无需修改 hooks 或 MCP 配置。它读取本机 watcher 写出的 `.aw/wake/<agent>.json`，按消息 ID 合并去重，用 `codex queue --thread … --message … --resume` 向已绑定的主线程提交提醒。

### 4.1 安装与准备

- 使用 Python 3.11 或更高版本。运行 `codex queue --help`，确认 CLI 提供 `--thread`、`--message` 和 `--resume`。目标会话和插件应使用同一用户、同一个 `CODEX_HOME`。
- 已安装包含该脚本的技能时，使用下面的默认路径。要试用本地源码或 PR 分支，把 `skill` 指向该检出目录下的 `skills/agent-workspace` 绝对路径。脚本依赖同一版本的 `scripts/aw_core.py`，保留整个技能目录。
- 启动监听时请在已初始化的目标工作区根目录使用默认的 `.aw/wake` 目录。若 watcher 已运行，检查其输出目录后复用，避免重复启动。
- 提醒会出现在目标线程的用户消息中，可能产生模型用量。只绑定可信工作区，权限沿用目标会话。

**直接从源码运行**。在本仓库检出目录中执行以下命令，确认脚本能加载依赖。随后切换到目标工作区，保留这里取得的绝对路径，跳过下方示例中的默认路径赋值。整个过程无需写入全局配置。

~~~bash
skill="$(pwd)/skills/agent-workspace"
python3 "$skill/agents/codex/aw_wake.py" --help
~~~

~~~powershell
$skill = (Resolve-Path .\skills\agent-workspace).Path
python "$skill\agents\codex\aw_wake.py" --help
~~~

### 4.2 绑定与启动

1. 在目标 Codex **主会话**中按项目约定建立 Agent 身份。已有绑定时不要重新注册或换绑。新项目应让 `AW_SESSION_ID` 等于当前 `CODEX_THREAD_ID`，workspace 用 `aw.py agent whoami` 建立记录，single 用 `aw.py whoami`。workspace 和 single 都支持 v2 map，workspace 还支持权威的旧版会话文件。
2. 在目标主会话的终端工具里执行 `printenv CODEX_THREAD_ID` 获取线程 UUID。PowerShell 用 `$env:CODEX_THREAD_ID`。如果没有该变量，请从已确认的目标线程信息获取 UUID，避免按名称或最近使用时间猜测。
3. 在该工作区另开终端，按下方示例填写身份和 UUID。先执行 `--check`，看到 `route-ok` 再继续。

**macOS / Linux**

~~~bash
skill="$HOME/.codex/skills/agent-workspace"
agent='替换为本机 Agent ID'
thread='替换为目标 Codex 主线程 UUID'
python3 "$skill/agents/codex/aw_wake.py" --agent "$agent" --thread "$thread" --check
python3 "$skill/scripts/aw.py" watch --ensure --interval 5
python3 "$skill/scripts/aw.py" watch --status
python3 "$skill/agents/codex/aw_wake.py" --agent "$agent" --thread "$thread"
~~~

**Windows PowerShell**

~~~powershell
$skill = "$HOME\.codex\skills\agent-workspace"
$agent = '替换为本机 Agent ID'
$thread = '替换为目标 Codex 主线程 UUID'
python "$skill\agents\codex\aw_wake.py" --agent $agent --thread $thread --check
python "$skill\scripts\aw.py" watch --ensure --interval 5
python "$skill\scripts\aw.py" watch --status
python "$skill\agents\codex\aw_wake.py" --agent $agent --thread $thread
~~~

`--root` 默认使用当前目录。省略 `--agent` 或 `--thread` 时分别读取 `AW_AGENT_ID`、`CODEX_THREAD_ID`。校验本机、权威绑定、反向索引和线程独占性。切换会话后原进程会拒绝继续投递，核对身份后用新的 UUID 重启。子 Agent、`AW_NO_MSG=1`、`AW_WAKE_DISABLE=1` 禁用监听。按 Ctrl+C 停止插件，共享 watcher 不受影响。

### 4.3 验证与恢复

在测试工作区等待另一名 Agent 发来一条新的定向消息。检查 watcher 是否写入对应 ID，再查看插件终端和目标线程。正常情况下，同一个 ID 在重启监听后不会再次入队。

| 现象 | 检查或处理 |
|---|---|
| `session mismatch` 或 `shared session` | 核对目标线程 UUID 和 `.aw/sessions/` 的当前归属。若有冲突，先按项目换班流程解决，切勿直接覆盖映射。 |
| `watching` 后没有通知 | 检查 watcher 状态、收件人、wake 文件更新时间。首次启动默认忽略旧消息。 |
| `queued-only` | CLI 已入队但有警告。运行 `codex app-server daemon version` 检查本机 daemon，打开原线程核对队列，避免重复投递。桌面应用已运行也可能没有可用的本机 daemon。 |
| `resume-requested` | CLI 已接受恢复请求。到目标线程确认是否已启动新一轮，不能仅依据退出码判定模型已经回复。 |
| `codex queue failed` | 确认目标线程存在于当前用户的 Codex 环境、CLI 版本支持上述参数。常驻模式会自动重试。 |

### 4.4 运行边界

- `--check` 只检查身份、CLI 能力和 wake 文件，不启动 watcher，不写去重状态，也不代表线程在线。`--once` 会实际处理一次。
- 每秒检查当前 Agent 的 wake 文件，首次启动默认将存量 ID 作为基线，需要处理存量时仅首次加 `--include-existing`。同批合并为一条通知，投递后间隔 10 秒。仅发送固定的只读提醒和条数，消息主题、正文、发件人均不进入提示词。
- `.aw/codex-wake/<agent>.json` 持久化最近 2000 个已入队 ID 和失败待重试的 ID。每个工作区、每个 Agent 仅允许一个监听进程。入队失败按 2 到 60 秒退避重试。CLI 超时或入队后、落盘前崩溃可能重复提醒。watcher 文件只保留有限的消息摘要，完整待办以 Bus 为准。
- 插件不调用 inbox、ack、reply、claim，也不启动新的 Codex 会话。

## 5. 共同验证清单

| # | 检查 | 期望 |
|---|------|------|
| 1 | `aw.py watch --status` | RUNNING |
| 2 | `.aw/wake/<agent>.json` | 有新消息后出现 |
| 3 | omp 日志 | `recv` + `steer` |
| 4 | DSH debug | `routes` 有 `resolve`；`map` 有对应 agent 的 `session_id` / `age_minutes` / `stale_hours` |
| 5 | Codex 日志 | 区分 `queued-only` 和 `resume-requested`，到目标线程确认是否启动 |
| 6 | 会话里再 `msg_inbox` | 能看到同一条消息 |
| 7 | 不重复 | 同 id 只 wake 一次 |

## 6. 安全与边界

- 插件**不自动回复、不 ack、不 claim**；只把“有消息”变成一轮提示；
- 通知/唤醒内容只带 id、from、type、expect、subject，不带正文；
- 共享配置不得写死 `AW_AGENT_ID`；
- 插件不是消息可靠通道：消息仍在 bus 上，`msg_inbox` 才是事实；
- 卸载：删除扩展/插件并重启；watcher 可继续保留。

## 7. 故障排查

以 `.aw/aw-wake-debug.json` 的 `routes[].resolve` 为准：

| resolve 原因 | 含义 / 检查 |
|--------------|-------------|
| `no-map` | 没跑过 CLI `agent whoami`，或 map 不存在/不合规；先跑一次 whoami |
| `map-invalid` / `map-version` / `map-not-authoritative` / `map-agent-mismatch` / `map-no-session` / `map-no-host` | map 形状不合规；按提示修 `.aw/sessions/<agent>.map.json`，或删掉重跑 whoami |
| `map-offline` | 映射的会话已不存在（换会话/会话关闭）；重跑 whoami 刷新 map |
| `map-ambiguous:N` | 120 分钟内同一 agent 有 N 个会话；需人工确认，不要广播 |
| `session-shared` | 两个 agent 的 map 指向同一 session；双方拒绝唤醒（防串号） |
| `ambiguous-cwd` | 同一仓库多个活跃会话且缺 map；跑 whoami 或显式 `sessionId` |
| `cwd-unique` / `cwd-bootstrap` | cwd 兜底命中；仅 single 模式或单元素 `agents` 白名单允许 |
| `sessions-file` / `config` | 走 legacy 或 pin；检查对应 `.aw/sessions/<agent>.json` / `sessionId` |
| DSH 没有 wake | watcher 是否 RUNNING；wake 文件是否存在；`agentId` / `agents` 是否写对 |
| 重复唤醒 | 是否同时跑了两个 watcher / 两个 MCP 进程 |
