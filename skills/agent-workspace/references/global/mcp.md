# MCP 适配层（stdio）

`aw_mcp.py` 把 `aw.py` 暴露成 MCP 工具，**不重写任何逻辑**：
每个工具调用都是 `aw.py` 子进程，CLI 仍是唯一事实源。

## 1. 形态

```text
agent 客户端 ──stdio──► aw_mcp.py（每个 agent 一个进程）
                              │ 子进程
                              ▼
                           aw.py
```

- **一个 agent 一个终端 / 一个进程**；
- 身份优先级：`--agent` > `AW_AGENT_ID` > 首次 `tools/call` 的 `agent_id`；
  仅在既无显式 `agent_id`、环境里也没有 `AW_AGENT_ID` 时才用 `by-session` 反查；
  声明身份优先，冲突 warn；
- 会话优先级：`--session` > `AW_SESSION_ID` > `PI_SESSION_ID` > `DSH_SESSION_ID`
  > `CLAUDE_SESSION_ID` > `proc-<pid>`；
  - 实际使用的来源写入 `.aw/sessions/<agent>.json` 的 `session_source`
    （`--session` / `PI_SESSION_ID` / `DSH_SESSION_ID` / `generated` / `mcp` …）；
  - `proc-<pid>` 只是兜底，审计上能区分“真会话”和“临时兜底”；
- 服务器进程启动时设置 `AW_AGENT_PID = 本进程 pid`（liveness 用这个）。
- MCP 调用写会话记录时带 `AW_FROM_MCP=1`，**不写** `.aw/sessions/<agent>.map.json`；
  映射只由真实会话（终端 / `--session` / `PI_SESSION_ID` 等）刷新。

### 会话↔agent 映射（v3）

`.aw/sessions/<agent>.map.json` 是「会话↔agent」的唯一权威映射：

```json
{
  "agent_id": "tree",
  "session_id": "session-488f...",
  "session_source": "DSH_SESSION_ID",
  "session_authoritative": true,
  "sessions": [
    {"session_id": "session-488f...", "source": "DSH_SESSION_ID", "at": "2026-11-10T23:37:00+08:00"},
    {"session_id": "session-bbbb...", "source": "PI_SESSION_ID", "at": "2026-11-10T23:20:00+08:00"}
  ],
  "host": "PC-A",
  "cwd": "E:/proj",
  "pid": 0,
  "updated_at": "2026-11-10T23:37:00+08:00",
  "map_version": 2
}
```

反向映射 `.aw/sessions/by-session/<sha256(session_id)[:16]>.json` 供会话从自身 session id 反查 agent id：

```json
{ "session_id": "session-488f...", "agent_id": "tree",
  "source": "DSH_SESSION_ID", "updated_at": "2026-11-10T23:37:00+08:00" }
```

- 只在真实会话来源下写；`generated` / `mcp` 只代表“某个进程用过这个身份”，不得用于会话定位；
- `sessions` 保留最近 8 条；120 分钟内出现不同 `session_id` 时追加并 warn，不覆盖历史；
- 同 `session_id` 60 秒内不重复写；写失败只 warn，退出码不变；
- `by-session` 最多 500 条 / 保留 7 天，写满清理最旧；`proc-*` 不写反向映射；
- 同一 `session_id` 已被另一个 agent 占用：不覆盖 `by-session`，当前 map 写
  `session_authoritative: false` 并 warn；
- `agent whoami --session <SID>`：已声明身份（`--agent` / `AW_AGENT_ID`）优先；
  两者都没有时才用反向映射，冲突时保留已声明身份并 warn；`--json` 的 `resolved_by` 为 `session-map`；
- 消费方读不到反向映射时回退到「唯一 cwd」规则，不得直接拒绝、更不得广播；
- 映射是本机文件，不跨机同步。

> **已知限制**：MCP 身份是**进程/配置级**，不是会话级：同一 profile 内的多个 DSH 会话共享同一个
> `AW_AGENT_ID`。本映射解决「插件该叫醒哪个会话」，不解决「两个会话共用同一 agent 身份」。
> 后者需要每会话显式传 `agent_id`，或每 BA 一个 profile。

## 1.1 安装（自动写配置）

> `mcp install` 直接支持 claude / cursor / vscode / claude-code。
> omp / mcode / DSH 的格式不同，见 §5.2。

```bash
aw.py mcp status                  # 检测各客户端是否已有 aw 条目
aw.py mcp install --client claude # 写 Claude Desktop 配置
aw.py mcp install --client cursor --path ~/.cursor/mcp.json
aw.py mcp install --client vscode --path .vscode/mcp.json
aw.py mcp ensure                  # 只对已存在的配置做安装
aw.py mcp print                   # 打印通用 JSON（手工粘贴）
```

行为：

- 写配置前**备份**为 `<name>.bak-<时间戳>`；
- 条目指向 `.aw/mcp/aw-mcp.cmd`（Windows）或 `.aw/mcp/aw-mcp.sh`（POSIX）包装器，
  包装器负责 `cd` 到仓库根，避免客户端不支持 `cwd`；
- 已安装且内容一致时输出 `ALREADY INSTALLED`，不重复写；
- `--dry-run` 只打印不改；
- **装完必须重启客户端**，MCP 工具才会出现在工具列表里。

## 2. 客户端配置

通用 stdio 配置：

```json
{
  "mcpServers": {
    "aw": {
      "command": "python",
      "args": ["<skill-path>/scripts/aw_mcp.py"],
      "cwd": "<repo-root>"
    }
  }
}
```

- `cwd` 必须是 workspace 根（或任一 worktree 目录，`aw.py` 会自己解析根）；
- **同一项目里的多个 BA 共用这一份配置**，不要在 `env` 里写死 `AW_AGENT_ID`——那样所有会话都会变成同一个身份；
- 身份来源优先级：`--agent` > 环境变量 `AW_AGENT_ID`（终端/启动器注入，适合一人一终端）> 首次 `tools/call` 的 `agent_id`；
- 首次带 `agent_id` 的调用会**绑定本进程身份**，并据此启动通知线程；同进程之后再带别的 `agent_id` 只影响那一次调用，不改绑（stderr 记 `已绑定 X，忽略 Y`）。

### 主动通知（notifications/message，默认开启）

MCP 进程默认启动一个后台线程，tail
`.aw/wake/<agent>.json`（或 `AW_WAKE_DIR` 指定目录），有新消息时发：

```json
{
  "jsonrpc": "2.0",
  "method": "notifications/message",
  "params": {
    "level": "info",
    "logger": "aw",
    "data": {
      "agent": "pcA-ba-1", "id": "a1b2c3d4", "from": "pcA-ba-2",
      "type": "question", "subject": "…", "expect": "reply",
      "at": "2026-11-10T08:00:00Z"
    }
  }
}
```

- 默认开启；关闭：环境变量 `AW_MCP_NOTIFY=0` 或启动参数 `--no-notify`；
- 只在 MCP 完成 `initialize` 之后发；
- 启动时对文件里已有消息做 seed，不重放；
- 同一条 `id` 只通知一次；
- 通知只带 id/type/from/expect，不带正文和路径；
- 需要同仓库有 `aw.py watch --ensure` 在写 wake 文件；
- 通知线程的身份取自上面的绑定（env 或首次调用的 `agent_id`）；两者都没有时不启动，stderr 会打印原因。

**宿主支持差异**：很多客户端只把 `notifications/message` 当日志，不会自动起一轮。
不支持时仍用 `msg_inbox` / `msg_wait`，通知只是提示。

## 2.1 没有环境变量时：每次调用带 agent_id

桌面端 agent 往往拿不到 `AW_AGENT_ID`。这种情况下，**每个工具都接受一个可选的 `agent_id` 参数**：

```json
{"name": "agent_whoami", "arguments": {"agent_id": "pcA-ba-1"}}
```

```json
{"name": "msg_send", "arguments": {
  "agent_id": "pcA-ba-1",
  "to": "pcB-ba-1",
  "type": "contract-change",
  "body": "v3 增加 mfaToken"
}}
```

规则：

| 情况 | 身份来源 |
|------|---------|
| 调用带 `agent_id` | 用它（优先） |
| 没带，但进程有 `AW_AGENT_ID` | 用环境变量 |
| 都没有 | `MISSING_AGENT_ID`，不执行 |

注意：

- `agent_id` 是**自报**的，工具只能校验它是否在 roster 里、是否 active，不能证明"你就是他"；
- 桌面端如果多个会话共用一个 MCP 服务进程，**必须每次带 `agent_id`**，否则无法区分；
- 这个参数会作为 `--agent` 传给 `aw.py`，行为与 CLI 完全一致。

### 2.1.1 显式仓库：`repo`

每个工具还接受可选的 `repo`：

| 参数 | 说明 |
|------|------|
| `repo` | 仓库根路径；透传为全局 `--repo`，必须排在子命令之前 |
| 省略 `repo` | 使用 MCP 进程的 cwd（与改动前完全一致） |

```json
{"name": "agent_whoami", "arguments": {
  "agent_id": "pcA-ba-1",
  "repo": "D:/proj/my-project"
}}
```

路径是否存在、是否 workspace 仓库，统一由 `aw.py` 校验；MCP 层不做路径存在性检查。

### 2.1.2 一个 MCP 服务多个项目

profile 里只配一条 `mcp-client`，`cwd` 指向**任一有效 workspace 仓库**作为默认值：

```json
{
  "mcpServers": {
    "aw": {
      "command": "python",
      "args": ["D:/path/to/agent-workspace/skills/agent-workspace/scripts/aw_mcp.py"],
      "cwd": "D:/proj/default-project"
    }
  }
}
```

之后每次调用传目标仓库即可操作其它项目，**新项目不需要改 DSH 配置、不需要重启**：

```json
{"name": "agent_whoami", "arguments": {
  "agent_id": "pcA-ba-1",
  "repo": "D:/proj/another-project"
}}
```

```json
{"name": "msg_list", "arguments": {
  "agent_id": "pcA-ba-1",
  "repo": "D:/proj/another-project",
  "all": true
}}
```

反例：**不设 `cwd`、调用时也不传 `repo`**，`aw.py` 会退化成宿主进程目录
（实测可能落到用户主目录并静默创建 `.aw`）。所以 `cwd` 仍必须填一个有效仓库；
`repo` 只负责“操作哪个项目”，不能替代 `cwd` 的安全默认值。

## 2.2 令牌：防止冒名

只靠 `agent_id` 是自报的，任何 agent 都能填别人的名字。开启令牌后：

```bash
aw.py agent register pcA-ba-1 --role ba --issue-token
# REGISTERED pcA-ba-1 (ba)
# TOKEN pcA-ba-1 3f9c...（只显示一次）
```

令牌是**按 agent 开启**的：`--issue-token` 自动生成，`--token <t>` 指定已有值；
不带这两个参数就不启用校验（向后兼容）。

- roster 只存 **SHA-256 哈希**，不存明文；
- 把 token 交给对应 agent（写进它的系统提示或私有配置），**不要提交到仓库**；
- 之后每次 MCP 调用带上：

```json
{"name": "msg_send", "arguments": {
  "agent_id": "pcA-ba-1",
  "token": "3f9c...",
  "to": "all",
  "body": "..."
}}
```

- 也可以设置环境变量 `AW_AGENT_TOKEN`；
- CLI 侧对应 `--agent-token <t>`（全局参数）；
- token 缺失或错误 → `BAD_TOKEN`，工具不执行；
- 轮换：`aw.py agent token pcA-ba-1`，旧 token 立即失效。

> 仍不完美：token 会出现在该 agent 的上下文里，理论上可被读取；
> 但它不会出现在**其他** agent 的上下文里，所以跨会话冒名被挡住了。
> 注册入口本身仍是信任式的——能写 `BA/plan/agents.json` 的人才能注册。

### 3.0 `agent_whoami` 的边界

MCP `agent_whoami` 返回的是**进程/配置身份**，不是会话身份：

- `session_source=mcp` / `session_authoritative=false`：只能用于确认 agent_id；
- 真实 `session_id` 请在会话 shell 里跑 `aw.py agent whoami --json`，
  或给 MCP 调用传 `session`（走反向映射）；
- 不要用 MCP `agent_whoami` 的 `proc-*` 作为 claim 的会话依据。

## 3. 工具

| 工具 | 作用 |
|------|------|
| `agent_whoami` / `agent_check` / `agent_roster` | 身份、一致性与名册；`agent_whoami` 在 MCP 下**不代表真实 session** |
| `hook_install` / `hook_status` | pre-push 校验（本机一次） |
| `agent_register` / `agent_activate` / `agent_deactivate` | 注册与启停 |
| `agent_publish` | 把名册提交并推送到 demand，其他机器可见 |
| `next_req` / `claim_next` / `claim_take` / `claim_adopt` / `claim_release` / `claim_list` / `claim_doctor` | 认领；团队模式的 `claim_next/take/adopt` 需传 `lease` |
| `lease_request` / `lease_grant` / `lease_renew` / `lease_release` / `lease_list` / `lease_show` | 跨机租约；BA `lease_request`，Planner `lease_grant`，详见 [leases.md](leases.md) |
| `msg_send` / `msg_report` / `msg_inbox` / `msg_show` / `msg_ack` / `msg_list` / `msg_flush` | 消息；`msg_report` 自动选 Planner / 广播 |
| `msg_wait` | 阻塞等新消息（≤120 秒，默认不消费） |
| `contract_check` | 契约门禁 |
| `verify` / `audit` / `doctor` / `stats` | 自检与指标 |
| `agent_presence` / `transport_status` | 在线状态、消息通道（只读） |
| `queue_add` / `queue_list` / `queue_sync` | 队列 |

参数与 CLI 一一对应；schema 里有枚举与必填项，agent 不需要读源码。

## 3.1 CLI → MCP 对照

agent 运行时不要 shell 调 `aw.py`；用同名工具。参数名基本一致（下划线/连字符差异见下）。

| CLI | MCP 工具 | 备注 |
|-----|----------|------|
| `aw.py verify` | `verify` | |
| `aw.py audit` | `audit` | |
| `aw.py doctor` | `doctor` | |
| `aw.py stats` | `stats` | 固定 JSON |
| `aw.py contract check` | `contract_check` | |
| `aw.py next-req` | `next_req` | |
| `aw.py lease request REQ` | `lease_request` | `ttl` / `branch` / `note` |
| `aw.py lease grant REQ` | `lease_grant` | `to` / `ttl` / `branch` / `note`；Planner only |
| `aw.py lease renew REQ` | `lease_renew` | `ttl` |
| `aw.py lease release REQ` | `lease_release` | `force` / `note` |
| `aw.py lease list` | `lease_list` | `json` / `all` / `no_fetch` |
| `aw.py lease show REQ` | `lease_show` | `json` / `no_fetch` |
| `aw.py claim next` | `claim_next` | `--ignore-unread` → `ignore_unread`；团队模式传 `lease` |
| `aw.py claim take REQ` | `claim_take` | `req`；团队模式传 `lease` |
| `aw.py claim adopt REQ` | `claim_adopt` | `branch`；团队模式传 `lease` |
| `aw.py claim release REQ` | `claim_release` | `remove_worktree` / `force` |
| `aw.py claim list` | `claim_list` | |
| `aw.py claim doctor` | `claim_doctor` | `repair` |
| `aw.py msg send` | `msg_send` | 字段同名 |
| `aw.py msg report` | `msg_report` | 自动选 Planner，否则 all |
| `aw.py msg inbox` | `msg_inbox` | `all` / `limit` / `full` |
| `aw.py msg list` | `msg_list` | 含已读，审计用 |
| `aw.py msg show ID` | `msg_show` | |
| `aw.py msg ack ID` | `msg_ack` | `reject` / `note` |
| `aw.py msg flush` | `msg_flush` | |
| `aw.py msg wait` | `msg_wait` | `timeout` / `consume` |
| `aw.py msg watch` | —（CLI only） | `--once` / `--interval` / `--watch-timeout` / `--json`；MCP 侧用 `msg_wait` |
| `aw.py queue add REQ` | `queue_add` | |
| `aw.py queue list` | `queue_list` | |
| `aw.py queue sync` | `queue_sync` | |
| `aw.py agent whoami` | `agent_whoami` | |
| `aw.py agent check` | `agent_check` | |
| `aw.py agent roster` | `agent_roster` | |
| `aw.py agent presence` | `agent_presence` | 本地 session + MQTT 缓存 |
| `aw.py transport status` | `transport_status` | 只读；配置用 CLI `transport set` |
| `aw.py agent register` | `agent_register` | |
| `aw.py agent activate/deactivate` | `agent_activate` / `agent_deactivate` | |
| `aw.py agent publish` | `agent_publish` | |
| `aw.py agent exit` | `agent_exit` | |
| `aw.py agent handoff/resume` | —（CLI only） | 换班要写 session map；MCP 不写 map |
| `aw.py agent bind/unbind` | — | MCP 用 `agent_id` 参数，不需要绑定 |
| `aw.py agent bootstrap` | — | 人类一次性操作，仅 CLI |
| `aw.py agent token` | — | 人类运维，仅 CLI |
| `aw.py init/migrate/upgrade` | — | 人类运维，仅 CLI |
| `aw.py mcp install` | — | 安装 MCP 本身，只能 CLI |

> 不能通过 MCP 执行 `bootstrap` / `token`：它们需要"系统外"的信任，
> 由人执行才成立（见 planner.md §0）。
## 4. 返回格式

每个工具返回一段 JSON 文本：

```json
{
  "ok": true,
  "exit_code": 0,
  "stdout": "...",
  "stderr": "...",
  "agent": "pcA-ba-1"
}
```

- `exit_code` 保留原语义（0 成功、3 业务拒绝、4 未读门禁）；
- `isError` 只在真正的失败时为 true（0/3/4 都算正常业务返回）；
- `ALREADY_HOLDING`、`UNREAD_MESSAGES` 都在 `stdout` 首行。

## 4.1 注册流程（推荐）

名册在仓库里（`BA/plan/agents.json`），所以 agent 之间能互相看见：

```text
① Planner 调 agent_register × 8
② Planner 调 agent_publish        → commit + push demand
③ 其他机器 git pull --rebase      → 拉到名册
④ 每个 agent 调 agent_roster      → 看到全部人和在线状态
⑤ 离岗调 agent_deactivate；收工调 agent_exit
```

- `agent_roster` 返回 JSON：`id / role / status / host / session_alive`；
- 没有 publish，名册只在本机，其他机器“不知道有谁”；
- 没有 pull，本机看到的是旧名册——**发送前先 pull**。

## 4.2 等待而不是轮询

> `msg_send` / `msg_ack` 只对 BA / Planner 开放；子 agent 调用会被拒绝。
> 子 agent 进程应设置 `AW_ROLE=dev`（或 roster 里 role=dev），不要复用 BA 的身份去发消息。

`msg_wait` 在服务端阻塞，最多 120 秒：

```json
{"tool":"msg_wait","arguments":{"timeout":120,"interval":5,"thread":"a1b2"}}
```

- 命中：返回 `{"found":true,"count":N,"messages":[...]}`，退出码 0；
- 超时：返回 `{"found":false}`，退出码 3（`isError=false`）；
- **默认不消费**：消息仍是未读，BA 自己决定何时 `msg_inbox` 或加 `consume:true`；
- 过滤器：`thread` / `contract` / `type` / `sender`。

这样一次工具调用就能等两分钟，替代 24 次 5 秒轮询。

## 5. 与 CLI 的关系

| 场景 | 用哪个 |
|------|--------|
| agent 客户端支持 MCP | `aw_mcp.py` |
| CI、脚本、人 | `aw.py` |
| 客户端不支持 MCP | `aw.py` + `AW_AGENT_ID` |

两者行为必须一致：改逻辑只改 `aw.py`，MCP 只做参数映射。

## 5.1 Linux / macOS

### 配置位置

| 客户端 | 路径 |
|--------|------|
| Claude Desktop (macOS) | `~/Library/Application Support/Claude/claude_desktop_config.json` |
| Claude Desktop (Linux) | `~/.config/Claude/claude_desktop_config.json` |
| Cursor | `~/.cursor/mcp.json` |
| VS Code | `<repo>/.vscode/mcp.json` |
| Claude Code | `<repo>/.mcp.json` |

### 配置

```json
{
  "mcpServers": {
    "aw": {
      "command": "python3",
      "args": ["/home/me/skills/agent-workspace/scripts/aw_mcp.py"],
      "cwd": "/home/me/proj/my-project"
    }
  }
}
```

### 身份

```bash
export AW_AGENT_ID=pcA-ba-1
omp
# 或一次性：
AW_AGENT_ID=pcA-ba-1 omp
```

### 客户端不支持 cwd 时

```sh
#!/usr/bin/env sh
# ~/bin/aw-mcp.sh
set -eu
cd "${AW_REPO_ROOT:-$HOME/proj/my-project}"
exec python3 "$HOME/skills/agent-workspace/scripts/aw_mcp.py"
```

```bash
chmod +x ~/bin/aw-mcp.sh
```

配置里 `"command": "/home/me/bin/aw-mcp.sh"`，`args` 留空。

### POSIX 启动器

CLI 侧有 `scripts/aw`（sh），等价于 Windows 的 `aw.cmd`：

```bash
./scripts/aw verify
# 或加入 PATH 后
aw verify
```

> `aw.py` 在 POSIX 上用 `fcntl.flock` 做锁，Windows 用 `msvcrt.locking`；行为一致。

## 5.2 客户端差异（omp / mcode / DSH）

同一个 `aw_mcp.py`，三个客户端的配置格式和工具命名都不同。

| 客户端 | 配置文件 | 父键 | 工具名 | 环境变量 |
|--------|----------|------|--------|----------|
| omp | `.omp/mcp.json` 或 `~/.omp/agent/mcp.json` | `mcpServers` | 原名 | 大概率继承终端；`${PI_SESSION_ID:-}` 可显式传 session |
| mcode | 项目根 `.mcp.json` 或 `~/.minimax/mcp.json` | `mcpServers` | 原名 | 源码里是显式构造；首次调用绑定身份 |
| DSH | `~/.dsh/profiles/<profile>/cordis.patch.yml` | YAML 列表 | `mcp__<server>__<tool>` | 必须显式转发 `AW_AGENT_ID` / `AW_SESSION_ID` |

### omp

```json
{
  "$schema": "https://raw.githubusercontent.com/can1357/oh-my-pi/main/packages/coding-agent/src/config/mcp-schema.json",
  "mcpServers": {
    "aw": {
      "type": "stdio",
      "command": "python",
      "args": ["/path/to/aw_mcp.py"],
      "cwd": "/path/to/repo",
      "env": { "AW_SESSION_ID": "${PI_SESSION_ID:-}" },
      "enabled": true,
      "timeout": 180000
    }
  }
}
```

- 支持 `cwd` 与 `timeout`，不需要包装器；
- `timeout` 是给 `msg_wait` 留的余量（若客户端按秒计，写 `180`）；
- 不要在配置里写死 `AW_AGENT_ID`：身份来自终端/启动器，或每次调用的 `agent_id`（首次调用会绑定为通知身份）。

### mcode

项目根放 `.mcp.json`：

```json
{
  "mcpServers": {
    "aw": {
      "type": "stdio",
      "enabled": true,
      "command": "python",
      "args": ["/path/to/aw_mcp.py"],
      "cwd": "./"
    }
  }
}
```

两个限制（源码确认）：

1. `cwd` 只接受 `./` 或 `${PLUGIN_ROOT}` 形式，不能写绝对路径；
2. `env` 是显式构造的，没有合并 `process.env` 的迹象——**先用 `agent_whoami` 验证**。

如果返回 `MISSING_AGENT_ID`：每次调用带 `agent_id`（首次会绑定通知身份）；仍不行就改用 CLI。
不要在一份共享 `.mcp.json` 里写死 `AW_AGENT_ID`，否则 8 个 agent 会变成同一个。

### DSH

追加到 `~/.dsh/profiles/<profile>/cordis.patch.yml`：

```yaml
- insert:
    - id: mcp-aw
      name: "@deepseek-ai/dsh-mcp-client"
      config:
        serverName: aw
        transport: stdio
        command: python
        args:
          - /path/to/aw_mcp.py
        cwd: /path/to/repo
        env:
          AW_AGENT_ID: !!js process.env.AW_AGENT_ID
          AW_SESSION_ID: !!js process.env.PI_SESSION_ID
        toolCallTimeoutMs: 180000
        failOnStartupError: false
```

> 新增插件必须用 `insert:`；只写 `- id: mcp-aw` 会被当成"覆盖已有条目"，
> 目标不存在时只打一行 warning 就跳过（日志：`patch: entry "mcp-aw" not found`）。

- DSH 会清洗环境变量，必须用 `!!js process.env.AW_AGENT_ID` 转发；
- 工具名带前缀：`mcp__aw__claim_next`、`mcp__aw__msg_wait`；
- 默认调用超时 60 秒，`msg_wait` 会超时，调大到 180000。

### 共同验证

```text
1. 调 agent_whoami（DSH: mcp__aw__agent_whoami）
2. stdout 里有 agent_id，exit_code = 0
3. 调 agent_roster
4. 调 msg_wait timeout=10
```

| 现象 | 原因 |
|------|------|
| MISSING_AGENT_ID | 环境没传进来 |
| not a git repository | cwd 不对 |
| msg_wait 60 秒断 | 客户端调用超时 |
| 工具列表里没有 | 服务没起 / 配置没加载 |

## 6. 限制

- 单次工具调用超时 180 秒（长任务请拆小）；
- 不提供流式输出；
- stdout 只能输出 JSON-RPC，日志一律走 stderr；
- 服务器不缓存身份：每次调用都从环境变量读取，防止中途被改。
