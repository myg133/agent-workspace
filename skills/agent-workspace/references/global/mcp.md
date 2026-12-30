# MCP（workspace stdio）

`aw_mcp.py` 一 agent 一进程，工具调用走 aw.py 子进程，逻辑只在 CLI。支持 MCP 的 agent 用工具，CI/脚本/人或无 MCP 用 aw.py（显式 AW_AGENT_ID）。单次 ≤180s，不流式；stdout 仅 JSON-RPC，日志 stderr。

## 安装与通用配置

~~~bash
aw.py mcp status
aw.py mcp install --client claude
aw.py mcp install --client cursor --path ~/.cursor/mcp.json
aw.py mcp install --client vscode --path .vscode/mcp.json
aw.py mcp ensure
aw.py mcp print
~~~
也支持 `--client claude-code`；ensure 只装已有配置。备份 `<name>.bak-<时间戳>`，写 Windows `.aw/mcp/aw-mcp.cmd` / POSIX `.aw/mcp/aw-mcp.sh`（cd 根），相同 `ALREADY INSTALLED`，`--dry-run` 不改，安装后重启客户端。

~~~json
{"mcpServers":{"aw":{"command":"python","args":["<skill-path>/scripts/aw_mcp.py"],"cwd":"<repo-root>"}}}
~~~
有效 workspace 根（或可解析 worktree）是必需的安全默认，否则落宿主目录、可能在 home 写 .aw。每工具可传 `repo`（转全局 `--repo`，子命令前；由 CLI 验路径/仓库）；省略用 cwd。一个 profile 配一条 mcp-client 即可服务多个项目：调用带 repo，无需改配置/重启。

## 身份与令牌

- 调用显式 `agent_id` 转 `--agent`（优先），其次每次读环境 `AW_AGENT_ID`；都无且反查未命中报 `MISSING_AGENT_ID`。无显式/环境身份才用 by-session（冲突留声明并 warn）；共用 MCP 进程时每调用必须附 agent_id，不在共享配置写死 AW_AGENT_ID。首次带 agent_id 绑定通知身份，后续异名只影响该调用、不改通知绑定（stderr `已绑定 X，忽略 Y`），不是把工具身份缓存死。
- session 优先 `--session` > `AW_SESSION_ID` > `PI_SESSION_ID` > `DSH_SESSION_ID` > `CLAUDE_SESSION_ID` > `proc-<pid>`；实际来源进 `.aw/sessions/<agent>.json` 的 session_source（generated/mcp 等）。启动设 `AW_AGENT_PID` 为 MCP pid；调用带 `AW_FROM_MCP=1` 不写权威 map。字段、v3/ map_version=2、反查与节流见 [并发](concurrency.md)。MCP 调用产生的 `session_source=mcp` 记录只是进程/配置身份，`proc-*` 不作 claim 会话依据；真实 session 与 PID 用 shell `aw.py agent whoami --json` / `aw.py agent presence --json`，或调用 MCP 时显式传 `session`。DSH 同 profile 多会话显式 agent_id 或独立 profile。
- 按 agent 启用：`aw.py agent register pcA-ba-1 --role ba --issue-token`（REGISTERED + TOKEN 只显示一次），或 `--token <t>`；无参兼容不验。role 可为 `ba` / `planner` / `user-delegate`；团队下自注册 pending，Planner 激活；已注册改角色需 Planner token。roster 只存 SHA-256，值私交本人，不提交；调用传 `token` 或 env `AW_AGENT_TOKEN`，CLI 全局 `--agent-token <t>`；缺/错 `BAD_TOKEN` 不执行。`aw.py agent token pcA-ba-1` 轮换即时失效。无 token 只能校验自报名是否 active；注册信任 BA/plan/agents.json 写权限。

## 主动通知

默认后台 tail `.aw/wake/<agent>.json`（或 AW_WAKE_DIR）；同仓库先 `aw.py watch --ensure`。只在 initialize 后发，seed 历史不重放，id 去重；无 env/首次绑定身份不启动，stderr 说明。`AW_MCP_NOTIFY=0` 或 `--no-notify` 关闭。宿主不转轮次时用 msg_inbox/msg_wait；无正文/路径。

~~~json
{"jsonrpc":"2.0","method":"notifications/message","params":{"level":"info","logger":"aw","data":{"agent":"pcA-ba-1","id":"a1b2c3d4","from":"pcA-ba-2","type":"question","subject":"…","expect":"reply","at":"2026-11-10T08:00:00Z"}}}
~~~

## CLI → MCP

参数用工具 schema，空格/连字符换下划线；REQ 用 `req`，ID 用 `id`。MCP 只保留状态变更与协作闭环，共 30 个工具；身份、诊断、维护类走 CLI。

| CLI（aw.py） | 工具与参数提示 |
|---|---|
| verify / audit / doctor / stats | `verify` / `audit` / `doctor` / `stats`（固定 JSON） |
| contract check / next-req | `contract_check` / `next_req` |
| lease request/grant/renew/release/list | `lease_request` / `lease_grant` / `lease_renew` / `lease_release` / `lease_list`；request=ttl/branch/note，grant=to/ttl/branch/note（Planner），renew=ttl，release=force/note，list=json/all/no_fetch；[租约](leases.md) |
| `aw.py claim next` / `aw.py claim take REQ` / `aw.py claim adopt REQ` | `claim_next`（--ignore-unread→ignore_unread）、`claim_take`（req）、`claim_adopt`（branch）；next/take 的 --ignore-pending→ignore_pending，团队需 `lease` |
| claim release / `aw.py claim list` | `claim_release`（remove_worktree/force）、`claim_list` |
| msg send/report/inbox/list/ack/wait/pending/reply | `msg_send`（同字段）、`msg_report`（team 仅 user-delegate 发 Planner，否则 all）、`msg_inbox`（all/limit/full）、`msg_list`（含已读审计）、`msg_ack`（reject/note）、`msg_wait`、`msg_pending`（overdue）、`msg_reply`（id/body/type） |
| agent roster / agent register / activate / deactivate / publish / exit | `agent_roster` / `agent_register` / `agent_activate` / `agent_deactivate` / `agent_publish`（commit+push demand）/ `agent_exit` |

CLI-only：`agent whoami` / `agent check` / `agent presence`（真实 session、PID 与状态）、`lease show`、`claim doctor`、`msg show` / `msg flush`、`queue add|list|sync`、`onboard`、`hook install|status`、`transport status`、`schema`；另有 `msg watch`（MCP 用 msg_wait）、`transport set`、`agent handoff/resume`（写真实 map）、`agent bind/unbind`（MCP 用 agent_id）、`agent bootstrap`/`agent token`（人类信任边界）、`init/migrate/upgrade`（运维）、`mcp install`。MCP 客户端要按 id 看消息时用 `msg_inbox {"all":true,"json":true}`（含正文）；要租约历史用 `lease_list {"all":true}`。

返回 JSON 文本 `{ok,exit_code,stdout,stderr,agent}`。0 成功、3 业务拒绝、4 未读门禁，均 `isError=false`；`ALREADY_HOLDING`/`UNREAD_MESSAGES` 在 stdout 首行。Planner/BA 注册后 publish，别机 pull --rebase；发送前先 pull；roster JSON `id/role/status/host/session_alive`，离岗 deactivate、收工 exit。

`msg_send`/`msg_ack` 仅 BA/Planner/user-delegate；workspace 有 active Planner 时 `msg report` 与 `decision` 仅 user-delegate（decision 也可 Planner），BA 转述不算用户意图。子 Agent 用 AW_ROLE=dev|qa|explore|deploy 或 roster 对应角色，不复用 BA。`msg_wait` 优先于轮询，参数 timeout（≤120s）/interval/consume、过滤 thread/contract/type/sender。命中 `{"found":true,"count":N,"messages":[...]}` exit 0；超时 found:false exit 3；默认不消费，consume:true 或 inbox 才推进。

## Linux / macOS

同上 JSON 用 python3/绝对 POSIX cwd。配置位置：macOS Claude Desktop `~/Library/Application Support/Claude/claude_desktop_config.json`，Linux `~/.config/Claude/claude_desktop_config.json`，Cursor `~/.cursor/mcp.json`，VS Code `<repo>/.vscode/mcp.json`，Claude Code `<repo>/.mcp.json`。`export AW_AGENT_ID=pcA-ba-1` 后 omp，或 `AW_AGENT_ID=pcA-ba-1 omp`。

不支持 cwd：`"command": "/home/me/bin/aw-mcp.sh"`、args 空；`chmod +x ~/bin/aw-mcp.sh`，脚本：
~~~sh
#!/usr/bin/env sh
set -eu
cd "${AW_REPO_ROOT:-$HOME/proj/my-project}"
exec python3 "$HOME/skills/agent-workspace/scripts/aw_mcp.py"
~~~
CLI `./scripts/aw verify` 或 PATH 后 `aw verify`（Windows aw.cmd 等价）；锁分别 fcntl.flock / msvcrt.locking。

## omp / mcode / DSH

- omp：`.omp/mcp.json` 或 `~/.omp/agent/mcp.json`，`mcpServers` 原名。通用配置加 `type:stdio`、`enabled:true`、`timeout:180000`（若秒制 180）、`env:{"AW_SESSION_ID":"${PI_SESSION_ID:-}"}`；支持 cwd，不需包装。schema：`https://raw.githubusercontent.com/can1357/oh-my-pi/main/packages/coding-agent/src/config/mcp-schema.json`。
- mcode：根 `.mcp.json` 或 `~/.minimax/mcp.json`，`mcpServers` 原名，`type:stdio`、`enabled:true`；cwd 只 `./` 或 `${PLUGIN_ROOT}`；env 显式构造，用 `agent_roster` 验证；身份/session 用 CLI `agent whoami --json`。缺身份每调用 agent_id，仍失败走 CLI；共享配置不写死 AW_AGENT_ID。
- DSH：追加 `~/.dsh/profiles/<profile>/cordis.patch.yml`，清洗 env，显式转发；新增必须 `insert:`（否则 `patch: entry "mcp-aw" not found`）。工具 `mcp__<server>__<tool>`，如 mcp__aw__claim_next / mcp__aw__msg_wait；默认 60s 不够。
~~~yaml
- insert:
    - id: mcp-aw
      name: "@deepseek-ai/dsh-mcp-client"
      config:
        serverName: aw
        transport: stdio
        command: python
        args: [/path/to/aw_mcp.py]
        cwd: /path/to/repo
        env:
          AW_AGENT_ID: !!js process.env.AW_AGENT_ID
          AW_SESSION_ID: !!js process.env.PI_SESSION_ID
        toolCallTimeoutMs: 180000
        failOnStartupError: false
~~~
验证 agent_roster（DSH mcp__aw__agent_roster）退出码 0，再 msg_wait timeout=10；身份/session 用 CLI `aw.py agent whoami --json`。缺身份查 env、not a git repository 查 cwd、60s 断查客户端超时、无工具查服务/配置是否加载。
