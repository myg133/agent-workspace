# BA 间消息（本地 inbox + bus + MQTT）

本地 inbox 投递缓存、MQTT 实时/presence、bus 审计/跨机兜底，按 id 去重；见 [transport.md](transport.md)。`refs/heads/bus` 是空树 orphan，一消息一空 commit（`git commit-tree`，不碰工作区）；永不 checkout/rebase/force-push，远端保护，CI 排除（`if: github.ref != 'refs/heads/bus'`）。demand 留契约正文、ADR、状态，禁提交对话；通知/交接/阻塞/提问及契约变更通知在 bus。

## 权限与报备

仅 BA/Planner/user-delegate 可 send/ack/flush；已注册以 roster role 为准（未注册看 `AW_ROLE`，`AW_ROLE` 只能降级如子 Agent=dev，不能把 BA 提权）；Dev/QA/Deploy/Explore 无写权，由父 BA 对外；Notifier 只读 `msg inbox --json --no-advance` 给 BA 摘要，不回复/ack。子 Agent 默认无消息权：独立进程 spawn 设 `AW_SUBAGENT=1`、`AW_NO_MSG=1`、`AW_ROLE=dev`（或 qa/explore）、`AW_SESSION_ID=<子会话 id>`，CLI msg/watch/claim/agent 拒 `SUBAGENT_NO_*`；OMP `task` 子会话按 `PI_SESSION_FILE` 位于 `*.jsonl/` 子目录自动识别，无需设 env，也不能给 `task` 传 env。任务卡需要看消息时，父会话先把 `msg inbox --json --no-advance` 重定向到 `.aw/tmp/triage/inbox.json` 再让子 Agent 读文件；只有独立进程且任务卡明确 `AW_MSG_READ=1` 时才只读 `msg inbox/list/show/pending`（强制不推进已读，写操作仍拒）。daemon 的 MCP 看不到调用会话，仍靠协议禁子 Agent 用 msg；`AW_FROM_MCP=1` 禁写 map。aw-wake 仅接 `data.agent == AW_AGENT_ID`，按 role/map 过滤；只允许 map 中的 authoritative `session_id` 对应当前 AW_SESSION_ID/PI_SESSION_ID steer。

workspace 有 active Planner 时，只有 [user-delegate](../roles/user-delegate.md) 可发用户授权类消息：`msg report`（新任务）与 `type: decision`（拍板）；BA 调用被工具拒绝（`TEAM_AUTHORITY`）。用户可先与本机 BA 讨论需求，BA 整理后 `handoff` 给 delegate，由 delegate 发 active Planner。BA 仍可发 question/blocker/fyi/handoff/contract-*；Planner 只认 `from=user-delegate` 的 report/decision，不看正文转述。`report` 默认 fyi/none，不代替 [租约](leases.md)，实现仍派 Dev。无 Planner 的 solo 仍由 BA `msg report` 广播；single 不变。

## 格式与寻址

Bus 标题 `[msg] <type> <subject> -> <target>`（subject 可空、**必须单行**：send/reply/ack 会把 CR/LF 归一为空格；多收件人逗号分隔），空行后 `---` 包住逐行 `key: value` 头（含 `subject:` 结构化字段），末尾正文；本地和 MQTT 用 JSON。读取端会恢复历史消息中因标题换行/告警文本错位的结构化头（不改写历史），`subject` 始终按单行输出；告警/诊断只走 stderr，`--json` 的 stdout 保持纯 JSON。

~~~text
[msg] contract-change user-api v3 -> pcB-ba-1

---
id: a1b2c3d4
from: pcA-ba-1
to: [pcB-ba-1]
at: 2026-10-21T07:40:12Z
type: contract-change
contract: user-api
version: 3
expect: ack
---
接口有变更，正文见契约文件。
~~~

字段：
- 必填 `id`（8 位 hex，重试不变）、`from`（当前 AW_AGENT_ID）、`to`（数组）、`at`（RFC3339 UTC Z）、`type`、`body`（≤2000 字符，超限报长度），JSON 含 `subject`；结构化头写 `subject:`（单行，历史兼容也可从 banner 恢复），拒绝含 CR/LF 的 subject。`cc` 同 to；`contract`/`version` 对 contract-* 必填，与 `BA/contracts/INDEX.md` 对齐。可选 `ref`（仓库相对 `路径 @ sha`，不用分支作引用）、`deadline`（逾期未 ack 巡检提醒）、`thread`（话题 id）、`priority`、`reply_by`（自由文本），ack 用 `re`/`result`（原 id + ok/no）。`reply`/`ack` 自动保留原消息 `ref`（`reply` 仅在原消息无 `ref` 时用 `--ref` 补），`msg show`/`list` 可见；thread 沿用原话题或原 id。契约正文放 BA/contracts/。
- to/cc 含本人、`all` 或 `role:<角色>` 即命中；所有 BA 物理可读，to 不是 ACL。输出区分 `→ me` 与目标。具名须在 BA/plan/agents.json active，all/role:ba 须至少一匹配；拒绝列可用名，应急 `--force` 记日志，注册/审批见 [身份](identity.md)。
- ref/body 禁本机绝对路径（如 `C:\proj`、`/Users/me`、`/home`、`\\server\share`）；`<repo-root>/` 前缀自动归一，代码可 `src/auth/login.ts:42`。仅正文 fenced code block 免路径校验，仍先删敏感路径。`feature-meta/manifest.json` 的 `demand_dir` 也用仓库相对路径。

## expect 与门禁

默认：`fyi/decision/contract-ack → none`；`question/blocker/handoff → reply`（返回信息/方案/裁决）；`contract-change → ack`（只确认收到）。`--expect none|ack|reply` 可覆盖，降级正文说明（尤其 handoff→ack；三类 reply 降级 stderr warn 不挡）；`--reply-by` 设期望时间。必须答的进入 `msg pending`，用 reply/ack 结清。pending 分 reply/ack 栏，标显式覆盖；`--overdue` 不带值用 reply 2h/ack 24h，带值统一。Planner 每日 pending，欠回复优先新任务；发送方不干等，msg_wait ≤120s，超时按 default。Planner 的 `msg inbox` 尾部对 `reply/ack` 或 `question/blocker/handoff/contract-change` 消息附派发卡片：先把消息落盘到 `.aw/tmp/triage/inbox.json`，再用 `task` 工具（OMP `agent:"scout"`）读文件回报 ≤30 行，不在主会话翻代码/CI；1–2 条便宜命令能看完的可自己跑，长期跟 CI 外派 BA 或交给 watcher 只报状态变化。

欠回复挡 claim next/take（exit 4，列前 5）、`agent exit`（exit 3，`--force` 可），不挡发消息。仅确认不需回复或已线下对齐才 `--ignore-pending` / `claim_next {"ignore_pending":true}`；未读门禁 `claim next` 返回 `UNREAD_MESSAGES`/4（`--ignore-unread`）。

~~~bash
aw.py msg send --to pcB-ba-1 --type contract-change --contract user-api --version 3 --body "..." [--cc ...] [--ref "path @ sha"] [--deadline ...] [--thread ...] [--priority p1]
aw.py msg inbox [--all] [--sender X] [--since 2026-10-21T00:00:00Z] [--full] [--no-fetch] [--limit N] [--json] [--no-advance]
aw.py msg list [--all] [--limit N] [--full]
aw.py msg show <id>
aw.py msg pending [--json] [--overdue [值]]
aw.py msg reply <id> --body "..."
aw.py msg ack <id> [--ok|--reject] [--note "附言"]
aw.py msg flush
aw.py hook install
aw.py msg doctor
aw.py msg lint --rev <sha>
~~~
0 已发送/已读，3 排队/拒绝/无消息。`.git/hooks/pre-push` 仅校验 bus；`git push --no-verify` 可绕，服务端 CI/pre-receive 兜底。doctor 扫无头/缺 expect/超长/绝对路径，发现即告警。

## 投递、读取与故障

先本地 inbox，push 前落 `.aw/outbox/`，成功才删；失败 `QUEUED`，下次 send/inbox 重试（修 remote/网络后 msg flush）。已落 bus 的 outbox 文件会被清理，不长期堆积。push 竞态 fetch 最新 tip 后重放 outbox，最多 4 次，远端只增不改。读取先 `ls-remote` 探针同 tip 不 fetch，`.aw/bus-cache/` 按游标增量解析并维护 `ids.txt` 索引，发送只核对索引而不是重扫全历史，commit 图顺序优先于 UTC。`msg show/ack/reply` 按 id 先查本地 inbox 和 bus 缓存，命中不 fetch、不扫全部 inbox。`git log bus` 空查 remote / `git fetch origin bus`；解析失败用 `msg list --all --full` 核 `---` 与必填；误删用 reflog 最后 commit + `git update-ref` 重建。

未读=(bus∪inbox)-`.aw/msg-read/<agent_id>.json` 中的 id；bus 优先，本地未进 bus 追加到尾；不按时间（乱序不漏）。`--limit` 取最旧 N，标仅真正显示的；`--no-advance` 不消费；旧时间游标首跑迁移，不重推历史。同 agent_id 共享 inbox/已读，Notifier 必须只读。

## 等待而非轮询

MCP `msg_wait {"timeout":120,"interval":5,"thread":"a1b2","contract":"user-api"}` 阻塞最长 120s；found:true+列表 exit 0、found:false exit 3，默认不读，`consume:true` 才推进。跨机/空闲优先 `aw.py watch --ensure --interval 5 --exec ./start-agent.sh --wake-dir .aw/wake`、`aw.py watch --status`，见 [trigger.md](trigger.md) / [transport.md](transport.md)；不支持长调用才轮询。

单 agent 收件箱用 `aw.py msg watch --once --json`（一轮，有 0/无 3）或 `aw.py msg watch --interval 2`（常驻 stdout）；按 AW_AGENT_ID 隔离。默认间隔 5s、每轮一次 ls-remote；`--watch-timeout` 0 不限；`--type`/`--sender` 仅显式过滤，不消费。常驻首启当前未读作 baseline（不算已通知，--once 仍能补）；扫描+标记由 `.aw/locks/msg-notified.lock` 原子去重，`.aw/msg-notified/<agent_id>.json` 分 `ids`/`baseline`。
