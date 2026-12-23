# BA 间消息（本地 inbox + bus + 可选 MQTT）

消息通道分三层：**本地 inbox**（投递缓存）、**bus 分支**（审计 + 跨机兜底）、
**MQTT**（实时 + presence）。三层按消息 id 去重，任意一层先到都能读；
配置与协议细节见 [transport.md](transport.md)。

## 0. 谁能写 bus

| 角色 | 发送 / ack | 读取 |
|------|-----------|------|
| Planner | ✅ | ✅ |
| BA | ✅ | ✅ |
| Dev / QA / Deploy / Explore | ❌ | 只读（一般也不需要） |
| Notifier | ❌ | ✅（只读） |

子 agent 与自己的 BA 交互，由 BA 决定是否对外发消息。

判定顺序：

1. `AW_ROLE` 环境变量（spawn 子 agent 时注入，如 `AW_ROLE=dev`）；
2. roster 里该 agent 的 `role`（`agent register <name> --role dev`）；
3. 都没有 → 按 `ba` 处理（向后兼容）。

不是 `ba` / `planner` 时，`msg send` / `ack` / `flush` 直接拒绝：

```text
错误: bus 只允许 BA / Planner 使用；子 agent 请与你的 BA 交互，不要直接发消息。
```

## 0.1 子 Agent 不接消息

子 Agent 默认**没有消息权**。父 BA 在 spawn 时设置：

~~~text
AW_SUBAGENT=1
AW_NO_MSG=1
AW_ROLE=dev      # 或 qa / explore
AW_SESSION_ID=<子会话 id>
~~~

效果：

- `aw.py msg` / `watch` / `claim` / `agent` 直接拒绝，返回 `SUBAGENT_NO_*`；
- OMP `aw-wake` extension 统一处理 MCP 通知与 wake 文件，只接收 `data.agent == AW_AGENT_ID`，并按 role / session map 过滤；
- 子 Agent 的结果通过任务返回值交回父 BA，不通过 bus。

**没有这些环境变量时**（omp 的 `task` 子 agent 与父会话同进程，env 无法按会话隔离），
工具改用会话形状判定：

```text
<sessions>/<project>/<ts>_<主会话>.jsonl              → 主会话
<sessions>/<project>/<ts>_<主会话>.jsonl/<Name>.jsonl → 子 agent
```

`PI_SESSION_FILE` 落在 `*.jsonl` 目录下即视为子会话，同样触发 `SUBAGENT_NO_*`；
子会话也不再改写 `sessions/<agent>.json` 与会话映射（否则会把权威 session 改成
子会话，唤醒插件随之判定 session 不一致而自禁）。

MCP 侧无法判定：`aw_mcp.py` 由 harness 的 daemon 拉起，进程 env 固定为启动时那个
agent，拿不到调用方会话 id。子 Agent 不碰 `msg` MCP 工具仍靠协议约束
（`AW_FROM_MCP=1` 至少阻断了会话映射写入）。

父 BA 只允许一个 **authoritative session** 收消息：`.aw/sessions/<agent>.map.json` 的 `session_id` 必须等于当前 `AW_SESSION_ID` / `PI_SESSION_ID`；不一致的会话不会 steer。

## 0.2 BA 接用户任务先报备

用户直接把任务交给 BA 时，BA 先报备，再 claim / 派单；实现类任务不得自己动手。

~~~bash
aw.py msg report --subject "用户新任务：REQ-001" \
  --body "来源：用户直接指派；目标：...；优先级：...；预期：..."
~~~

行为：

- 有 active Planner → 只发 Planner；
- 没有 active Planner → 广播给所有 active agent；
- 默认 type=fyi、expect=none，不需要 ack；
- 报备不是 claim 的前置门禁，但必须先留下记录。

> 跨机认领的互斥不由这条 `msg report` 保证：团队模式（有 `origin` + active Planner）必须先走 `lease request` → Planner `lease grant` → `claim ... --lease <id>`；详见 [leases.md](leases.md)。`msg report` 只是任务来源知会，不能替代租约。

## 1. 为什么还需要 bus

| 方案 | 冲突 | 历史噪音 | 跨机 | 结论 |
|------|------|---------|------|------|
| 只写本地文件 | 无 | 无 | ❌ 不共享 | 仅作投递缓存 |
| 提交到 demand | 有 | **严重**（80 条/天） | ✅ | 污染需求历史 |
| **空 commit 到 bus** | **无** | 隔离在独立分支 | ✅ | **审计事实** |
| MQTT | 无 | 无 | ✅ | 实时层，会断线/丢包 |

三层组合：

```text
本地 inbox  → 同机立即可读、离线可读
MQTT        → 跨机实时唤醒；失败由 bus 补
bus         → 不可变审计 + 跨机兜底；MQTT 只是加速
```

bus 是**零文件的 orphan 分支**，每条消息一个空 commit。约 250 字节/条，一个月 0.5MB。
没有配 MQTT 时，bus 同时承担投递职责，行为和旧版本一致。

## 2. 分支约定

```text
refs/heads/bus      # orphan，tree 为空，永远不 checkout
```

> bus 是审计事实，不是唯一投递路径。MQTT/本地 inbox 失败或没配置时，
> 消息仍然通过 bus 送达；bus 被 force-push 抹掉则历史审计不可恢复。

三条铁律：

1. **不要 checkout bus**（空树会把工作区文件删掉）。工具内部用 `git commit-tree`，不碰工作区。
2. **禁止 force-push**（在远端开分支保护），否则全队通信历史被抹。
3. **CI 排除 bus 分支**（`if: github.ref != 'refs/heads/bus'`）。

## 3. 消息格式

bus 上 commit message 就是消息；本地 inbox 与 MQTT payload 是同一组字段的 JSON：

```json
{
  "id": "a1b2c3d4", "from": "pcA-ba-1", "to": ["pcB-ba-1"],
  "cc": ["pcA-ba-2"], "at": "2026-10-21T07:40:12Z",
  "type": "contract-change", "expect": "ack",
  "ref": "BA/contracts/user-api/v3.md @ 4f2a9c1",
  "contract": "user-api", "version": "3",
  "subject": "user-api v3", "body": "…"
}
```

bus commit message 形式：

```text
[msg] contract-change user-api -> pcB-ba-1

---
id: a1b2c3d4
from: pcA-ba-1
to: [pcB-ba-1]
cc: [pcA-ba-2]
at: 2026-10-21T07:40:12Z
type: contract-change
ref: BA/contracts/user-api/v3.md @ 4f2a9c1
contract: user-api
version: 3
deadline: 2026-10-22T00:00:00Z
---
`POST /login` 增加可选 `mfaToken`，v1 消费者不受影响。
```

| 字段 | 必填 | 说明 |
|------|------|------|
| `id` | ✅ | 8 位十六进制，重试不变 |
| `from` | ✅ | 自动填当前 `AW_AGENT_ID` |
| `to` | ✅ | 数组；`all` / `role:ba` / `agent_id` |
| `cc` | — | 同上 |
| `at` | ✅ | RFC3339 UTC（`Z`） |
| `type` | ✅ | 见下 |
| `ref` | — | **仓库相对路径** `路径 @ sha`，**不要写分支名、不要写本机绝对路径** |
| `contract`/`version` | contract-* 必填 | 与 `BA/contracts/INDEX.md` 对齐 |
| `deadline` | — | 超时未 ack 由巡检提醒 |
| `thread` | — | 话题 id |
| `expect` | 按 type | `none` / `ack` / `reply` |
| `reply_by` | — | 期望回复时间（自由文本） |
| `re`/`result` | ack 时 | 被回执的消息 id + ok/no |
| body | ✅ | ≤ 2000 字符；超限报错会给出当前长度，契约正文放 `BA/contracts/` |

类型：`fyi` `question` `blocker` `handoff` `contract-change` `contract-ack` `decision`。

### 反馈义务（expect）

每条消息都要说明**要不要反馈**；不写则按 type 推导：

| type | 默认 expect | 含义 |
|------|-------------|------|
| `fyi` / `decision` / `contract-ack` | `none` | 知会，不用回 |
| `question` / `blocker` / `handoff` | `reply` | 必须回一条消息 |
| `contract-change` | `ack` | 必须回执 |

可用 `--expect none|ack|reply` 覆盖，`--reply-by` 写期望时间。

规则：

- `expect=reply/ack` 的消息会进入对方的 `msg pending`；
- 对方用 `msg reply <id>` 或 `msg ack <id>` 结清；
- **发送方不要原地干等**：用 `msg_wait` 等 ≤120 秒，超时按 `default` 继续；
- Planner 每天跑 `msg pending`，欠回复优先于新任务。

#### ack 还是 reply

| expect | 用于 | 典型类型 |
|---|---|---|
| `reply` | 对方需要**产出信息**：回答、方案、交接内容、裁决 | question / blocker / handoff |
| `ack` | 对方只需要**确认收到**：知会、通知、单向下发 | fyi / contract-change |

- 不要把 `reply` 当“收到请回复”用——那就是 `ack`；
- 允许覆盖默认值，但**降级要在正文说明理由**（一句即可），尤其是 `handoff → ack`；
- 反例：`fyi` 写“请回复确认”却用 `expect=reply`，会让对方写一段没必要的正文；
- `msg send` 对 `question/blocker/handoff` 降级为 `ack/none` 时会在 stderr 提示，不阻断。

`msg pending` 分两栏显示：

```text
需回复（reply）2 条
需回执（ack）6 条
```

`--overdue` 不带值时按 `reply 2h / ack 24h` 过滤；带值则统一阈值。
每行标注 `[覆盖默认: fyi 默认 none]`，一眼看出这是显式要求还是类型默认。

#### 写入端校验（推荐）

```bash
aw.py hook install      # 写 .git/hooks/pre-push
aw.py msg doctor        # 扫描历史：无头 / 缺 expect / 超长 / 绝对路径
aw.py msg lint --rev <sha>
```

- pre-push 只校验 bus 提交，不干扰其它分支；
- 可被 `git push --no-verify` 绕过，服务端仍需 CI / pre-receive 兜底；
- `msg doctor` 出现即告警，不要等审计才发现。

#### 强制门禁

欠回复不是“建议”，会挡住下一步：

| 动作 | 有欠回复时 |
|------|-----------|
| `claim next` / `claim take` | 拒绝，exit 4，列出前 5 条 |
| `agent exit` | 拒绝，exit 3（`--force` 可强退） |
| 发新消息 | 不挡（回复本身就是发消息） |

跳过：

```text
claim_next {"ignore_pending": true}
```

只在确认对方不需要回复、或已经线下对齐时使用。

```text
msg_send {"to": "pcB-ba-1", "type": "question", "expect": "reply",
          "reply_by": "2026-10-25T18:00Z", "body": "..."}
msg_pending {}
msg_reply {"id": "a1b2", "body": "..."}
```

### 收件人校验

`msg send` 只允许发给**已注册且 active** 的 agent：

| 收件人 | 规则 |
|--------|------|
| 具名 `pcA-ba-1` | 在 `BA/plan/agents.json` 中且 `status=active` |
| `all` | 至少一个 active |
| `role:ba` | 至少一个该角色 active |

未注册 → 拒绝并列出可用名字。应急可 `--force`，但会在日志里留下痕迹。
名册由 BA 自注册、Planner 审批（`agent_activate`）；详见 `references/global/identity.md`。

### 路径约定（重要）

消息会跨机器读，**不能出现本机绝对路径**：

| 场景 | 写法 |
|------|------|
| 引用仓库内文件 | `BA/contracts/user-api/v3.md`（推荐） |
| 带根占位 | `<repo-root>/BA/contracts/user-api/v3.md` → 发送时自动归一化为相对路径 |
| 引用代码位置 | `src/auth/login.ts:42` |
| 禁止 | `C:\proj\BA\...`、`/Users/me/...`、`/home/...`、`\\server\share` |

`aw.py msg send` 会拒绝以上绝对路径（`ref` 和 `body` 都检查），原因有两个：

1. **跨机不可读**：Mac / Linux 上没有 `C:\`；
2. **泄露目录结构**：用户目录、机器名、项目布局都会进入 bus 历史，且无法撤回。

> `body` 里的 **fenced code block**（```...```）不参与路径检查，方便贴日志/示例；
> 但这是豁免，不是鼓励——能在贴之前删掉的路径，仍然应该删。

同理，`feature-meta/manifest.json` 的 `demand_dir` 也存仓库相对路径，不存本机路径。

## 4. 寻址与可见性

> **物理上所有 BA 都能读到所有消息。`to` 是路由标签，不是访问控制。**

判定“这条是不是发给我的”：

```text
to/cc 含 我的 agent_id   → 是
to/cc 含 all             → 是（广播）
to/cc 含 role:<我的角色>  → 是
其余                     → 不是
```

命令行输出必须带标记：

```text
2026-10-21T07:40Z  pcA-ba-1  → me         contract-change  user-api@3
2026-10-21T07:45Z  pcA-ba-2  → pcB-ba-1   question
```

## 5. 命令

```bash
aw.py msg send --to pcB-ba-1 --type contract-change \
  --contract user-api --version 3 --body "..." \
  [--cc ...] [--ref "path @ sha"] [--deadline ...] [--thread ...] [--priority p1]

aw.py msg inbox [--all] [--sender X] [--since 2026-10-21T00:00:00Z] [--full] [--no-fetch]
aw.py msg list  [--all] [--limit N]
aw.py msg ack <id> [--ok|--reject] [--note "附言"]
aw.py msg flush           # 重试 outbox 里的未发送消息

# 通道配置（不写 JSON；没有 broker 时 auto 就是 bus）
aw.py transport status
aw.py transport set --mqtt-host 192.168.1.10 --mqtt-port 1883 --no-mqtt-tls
aw.py transport test
aw.py transport set --mode local

# 在线状态（本地 session + MQTT retained 缓存）
aw.py agent presence
```

退出码：`0` 已发送/已读；`3` 已排队（网络失败）、被拒绝或无消息。

## 6. 离线与并发

- **先写本地 inbox**：同机 agent 立刻能读；即使后续网络全失败也不丢。
- **发送先落 `.aw/outbox/`**：push 成功才删除；失败返回 `QUEUED`，下次 send/inbox 自动重试。
- **MQTT 只是加速**：publish 失败时 `auto` 降级 bus；`mqtt` 模式直接报错。
- **并发推送**：push 被拒 → 重新 fetch → 基于最新 tip 重放 outbox → 再 push（最多 4 次）。
- **读取先探针**：先 `ls-remote` 只查远端引用（~100ms），与本地 tip 一致就跳过 fetch；解析结果缓存在 `.aw/bus-cache/`，只解析游标之后的新提交，不再每次扫全历史。
- **永不 rebase / force**：远端历史只增不改，消息顺序 = push 顺序。
- **时间戳用 UTC**：跨机时钟不一致时仍可比；排序以 commit 图为准。

## 7. 已读状态（按消息 id，不按时间）

**本机状态，不走 git**：`.aw/msg-read/<agent_id>.json` 记录"已读过哪些消息 id"。

```text
未读 = (bus 消息 ∪ 本地 inbox 消息) - 已读 id 集合
```

合并按消息 `id` 去重：bus 优先，只在本地 inbox、还没进 bus 的消息追加在末尾。
MQTT 先到不会丢；bus 追上后同 id 自动合并。

为什么不用 `(at, id)` 时间游标（1.7.0 及更早）：

| 问题 | 后果 |
|------|------|
| 消息按发送端时钟排序 | 时钟慢的机器发来的消息 `at` 更早 → 永远排在上次游标之前 → **被静默跳过** |
| 乱序到达（重试、补推） | 同上，直接丢 |
| `--limit` 只显示最新的 N 条，游标却推到最新 | 更旧的未读被永久跳过 |
| 读一次就算消费 | 任何以同 `agent_id` 运行的进程（如 Notifier）都会替 BA 消费 |

现在的规则：

- **按 id 判断已读**：与时钟无关，乱序到达照样能看见；
- **按 `agent_id` 隔离**：A 读过不影响 B；
- `--limit` 取**最旧的 N 条**，且只标记真正显示过的；
- `--no-advance` 不标记（Notifier 专用）；
- 旧游标在首次运行时自动转换成等价的 id 集合，不会重复推送历史消息。

**注意**：同一个 `agent_id` 等于同一个收件箱。BA 和它的 Notifier、或者两个同名会话，
共享同一份已读集合——所以 Notifier 必须用 `--no-advance`，且名称必须一会话一个。

## 8. 和 demand 的分工

| 内容 | 通道 | 理由 |
|------|------|------|
| 通知、提问、交接、阻塞 | bus | 高频、短命 |
| 契约变更通知 | bus（正文在 demand） | 通知是消息，契约是事实 |
| 契约、ADR、需求状态 | demand | 需要 review 与追溯 |

**禁止**把对话直接提交到 demand——那会让需求历史不可读。

## 9. 谁在读消息

BA 不会主动读——所以分两层：

| 层 | 作用 |
|----|------|
| **门禁** | `claim next` 发现未读 → `UNREAD_MESSAGES`，exit 4，不读不许领新任务 |
| **Notifier** | 只读子 agent，跑 `msg inbox --json --no-advance` 整理摘要交回 BA（不推进游标） |
| **watcher / MQTT** | 只负责叫醒；消息仍是 bus + 本地 inbox 的事实 |

Notifier 的硬限制（只读、不回复、不 ack）见 `references/roles/notifier.md`。

## 10. 故障处理

| 现象 | 处理 |
|------|------|
| `QUEUED` 一直不消失 | 检查 remote/网络；恢复后 `aw.py msg flush` |
| `git log bus` 为空但发过消息 | 检查是否推到了别的 remote；`git fetch origin bus` |
| 消息解析失败被忽略 | 检查 `---` 分隔与必填字段；`aw.py msg list --all --full` 看原文 |
| bus 被误删 | 最后一条消息的 commit 仍在 reflog；用 `git update-ref` 重建 |

## 11. 等待消息（优先于轮询）

能阻塞就不要轮询。MCP 形态下用 `msg_wait`，一次调用最长 120 秒：

```json
{"timeout":120,"interval":5,"thread":"a1b2","contract":"user-api"}
```

| 结果 | 返回 | 退出码 |
|------|------|--------|
| 命中 | `found:true` + 消息列表 | 0 |
| 超时 | `found:false` | 3 |

默认**不消费**（不推进已读）；需要消费时加 `consume:true`。

**空闲时不要让模型醒着。** 比 `msg_wait` 更省的是 watcher：

```bash
# 每台机器一个；有 MQTT 时实时收，没配 MQTT 时只 fetch；都不调模型
aw.py watch --ensure --interval 5 --exec ./start-agent.sh --wake-dir .aw/wake
aw.py watch --status
```

配了 MQTT 时 watcher 订阅 inbox，延迟约 1 秒；bus 仍按 `--interval` 轮询兜底。
详见 [trigger.md](trigger.md) 与 [transport.md](transport.md)。

只有在客户端不支持长工具调用时，才退回定时轮询；不要把它当默认。

### 单 agent 监听自己的收件箱（`msg watch`）

`aw.py watch` 是**每台机器一个**的唤醒器（按 `to`/`cc` 展开要拉起哪些 agent）；
如果 agent 想自己盯着自己的收件箱，用 `msg watch`，按 `AW_AGENT_ID` 隔离：

```bash
aw.py msg watch --once --json     # 扫一轮：有消息 exit 0，没有 exit 3
aw.py msg watch --interval 2      # 常驻：有新消息就打印到 stdout
```

| 参数 | 说明 |
|------|------|
| `--once` | 只扫一轮就退出，适合每回合开始 / 任务切换前调用 |
| `--interval` | 扫描间隔，默认 5 秒；每轮只做一次 `ls-remote` 引用探测 |
| `--watch-timeout` | 常驻模式最长运行秒数，0 表示一直运行 |
| `--json` | 输出结构化结果，便于脚本解析 |
| `--type` / `--sender` | 只在显式传入时过滤（默认不过滤，所有类型都会叫醒） |

- 输出直接走 stdout，agent 读输出即可，不需要额外的投递通道。
- 通知与已读**解耦**：watch 只负责叫醒，不消费消息；已读仍由 `msg inbox` 推进。
- 常驻模式首次启动以当前未读为基线，不补发历史积压；基线不算"已通知"，所以之后用 `--once` 仍能把存量补出来。
- 同一个 agent 并发跑多个 watch 时，同一条消息只会投递一次：领取动作（扫描 + 标记）在 `.aw/locks/msg-notified.lock` 下原子完成。
- 状态落在 `.aw/msg-notified/<agent_id>.json`：`ids` 是已通知、`baseline` 是首启基线；两者都按 `agent_id` 隔离。

## 12. 规模

| 指标 | 数值 |
|------|------|
| 单条 commit | ~250 B |
| 4 BA × 20 条/天 | ~20 KB/天 |
| 一年 | ~7 MB |
| 拉取成本 | 增量 fetch，只有新 commit |
| MQTT 延迟 | ~1 s（watcher 订阅） |
| bus 兜底 | MQTT 断线后按 `--interval` 轮询 |
