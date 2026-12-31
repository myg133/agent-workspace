# Changelog

本项目遵循 [Semantic Versioning](https://semver.org/)。

## [2.15.4] - 2026-12-31

### 修复：workspace 顶层 whoami 别名

- workspace 模式支持顶层 `aw.py whoami`（等价 `aw.py agent whoami`），与 single 模式命令一致；子 Agent 仍按 `SUBAGENT_NO_*` 拒绝。

## [2.15.3] - 2026-12-30

### 修复：恢复角色子 Agent 与通用唤醒提示

- 子 Agent 按角色定义（Explore / Dev / QA / Deploy / Notifier），任务卡写明角色、角色契约、读写范围和产出；Dev 必须可写 worktree，不能用只读 Explore/scout 代替，平台通用 Agent 只是执行载体。
- 唤醒提示统一为平台/角色无关文案：看消息索引、按当前角色处理、较重调查/实现/验证派角色子 Agent、主会话只留结论/派发/对外沟通；移除 OMP/DSH/agy 中硬编码的工具名和 Planner/BA 分支。
- 平台子 Agent 映射集中到 `agent-plugins.md`；同步 SKILL、Planner/BA/子 Agent 角色、探索/预算/预检、消息、single 文档、agy 规则与 Planner triage 卡片；更新回归测试。

## [2.15.2] - 2026-12-29

### 修复：子 Agent 提示词可执行，Planner/BA 真正会派发

- OMP 唤醒按 roster/session 解析角色（不再只信 `AW_ROLE` 环境变量），Planner 唤醒明确给出 `task` 工具调用：消息先落盘 `.aw/tmp/triage/inbox.json`，再派 `agent:"scout"` 读文件回报 ≤30 行；BA 唤醒提示读代码/日志、实现、验证用 `task` 工具（`scout` / `task`）。
- Planner 派发卡片改为落盘 + 子 Agent 读文件，不再要求 OMP 无法传入的 `AW_MSG_READ=1`；独立进程子 Agent 的只读消息口子保留。
- 同步 SKILL/Planner/BA/Explore/Subagent/探索/预算/消息/单机 OMP 文档：OMP `task` 工具映射明确，去掉“无 diff 不 spawn”和“≤10 轮不派”对只读调查的误伤；DSH/agy 唤醒文案同步更新。

## [2.15.1] - 2026-12-28

### 修复：消息发送慢与 outbox 残留

- 修复 bus 缓存游标校验：`_commit_exists` 改用 `git cat-file -t`，避免在某些 Git for Windows 版本下 `^{commit}` 失败导致每次读取都重扫全部 bus 历史。
- 新增 bus id 索引 `.aw/bus-cache/ids.txt`：发送时 `_undelivered` 只读 id 索引和游标之后的新提交，不再每次解析全量 bus 缓存（6,600+ 条 / 7MB）。
- 修复 `.aw/outbox` 清理：已落 bus 的消息文件会被删除；失败/未发送文件保留，不再长期堆积。
- `msg show/ack/reply` 按 id 先查本地 inbox 和 bus 缓存，命中即返回，不必默认 fetch 或扫全部 inbox。
- 新增 outbox 清理、缓存游标复用测试。

## [2.15.0] - 2026-12-27

### 新增：user-delegate 用户代理角色

- 新增 workspace 主 Agent 角色 `user-delegate`（`references/roles/user-delegate.md`）：代表本机用户向 Planner 发 `msg report` / `decision`，可收发/回复消息；不 claim、不 lease、不实现/测试/部署。
- 团队模式（workspace 有 active Planner）下，`msg report` 与 `type: decision` 仅允许 `user-delegate` 发送（`decision` 也允许 Planner）；BA 调用返回 `TEAM_AUTHORITY`，仍可发 question/blocker/fyi/handoff/contract-*。BA 可与用户讨论需求后 handoff 给本机 delegate；Planner 只认 `from=user-delegate` 的用户意图，租约只给 delegate 报备或 Planner 已入队的 REQ。
- 已注册角色以 roster 为准，`AW_ROLE` 只能降级（如子 Agent=dev）不能提权；团队下已注册角色变更需 Planner 令牌；`user-delegate` 不能 claim（`USER_DELEGATE_NO_CLAIM`）。
- 兼容：workspace 无 active Planner 的 solo 与 single 模式保持旧行为（BA 仍 `msg report` 广播 / 发 decision）；消息协议、bus、MQTT、租约格式不变。OMP 唤醒允许 `user-delegate`。
- 同步 BA/Planner/User Delegate 角色、messaging/identity/mcp/leases/decision-rights/agent-plugins、SKILL.md 与 README；新增团队授权与兼容性测试。

## [2.14.0] - 2026-12-24

### 新增：Planner 只做编排，调查派子 Agent

- Planner `msg inbox` 尾部对 `reply/ack` 或 `question/blocker/handoff/contract-change` 消息附派发卡片：消息 id、只读范围、回报上限，提示交给 Explore 子 Agent，不在主会话翻代码/CI 日志。
- 子 Agent 只读消息口子：`AW_MSG_READ=1` 允许 `msg inbox/list/show/pending`，强制不推进已读；`send/ack/reply/flush/watch/claim` 仍拒绝。single 模式 `msg inbox` 同步（强制只读，不 consume）。
- OMP / DSH 唤醒文案按角色区分：Planner 唤醒改为“先看索引、较重调查派子 Agent”，BA 保持原提示。
- 同步 `planner.md`（编排与调查）、`explore.md`、`subagent-contract.md`、`exploration.md`、`messaging.md`、SKILL.md 规则。
- 新增 workspace / single 只读消息与 Planner 派发卡片测试。

## [2.13.0] - 2026-12-23

### 精简：MCP 工具面收缩到 30 个

- MCP 只保留状态变更与协作闭环：identity 注册/名册/启停/发布、`next_req`、lease、claim、msg、`contract_check`、`verify`、`doctor`、`stats`、`audit`；共 30 个工具。
- 移除 15 个只读/维护类 MCP 工具：`agent_whoami`、`agent_check`、`agent_presence`、`transport_status`、`claim_doctor`、`hook_install`、`hook_status`、`schema`、`onboard`、`queue_add/list/sync`、`msg_flush`、`lease_show`、`msg_show`；对应 CLI 命令保留。
- 身份/session/PID 改由 CLI 负责：`agent whoami` / `agent presence` / `claim doctor` / `queue` / `hook` / `schema` / `onboard`；MCP `agent_roster` 仅作身份/名册检查，不再承担真实 session 或 PID。
- 消息按 id 取全文改用 `msg_inbox --json` / `msg_list --json`；租约单 REQ 历史用 `lease show` 或 `lease_list --all`；Notifier 白名单同步。
- 更新 `references/global/mcp.md`、BA/Planner/Notifier 角色、leases/onboarding 文档；`aw.py schema` 的 `cli_only` 补齐 15 个命令。
- 测试覆盖 30 工具面、首次调用绑定身份、非权威 session、令牌、MCP 通知；workspace 与 single 回归通过。

## [2.12.1] - 2026-12-23

### 精简：提示词文档与脚本

- 压缩 SKILL.md、references 与 assets/templates：87 个文件由 9,307 行 / 340,159 字节降至 1,547 行 / 152,433 字节；保留现有文件名、相对链接、命令/参数、协议字段与模板占位符。
- 合并脚本重复分支与参数注册：scripts 与 agents 由 9,695 行 / 389,039 字节降至 7,616 行 / 326,464 字节；CLI 与 MCP 45 个工具的行为保持不变。
- workspace、single、Codex wake 回归通过（租约用例在最终修复后单独复测）。

## [2.12.0] - 2026-12-23

### 新增：跨机认领租约

- 新增 `references/global/leases.md`：团队模式（有 `origin` + active Planner）下，跨机认领必须由 Planner 在 `demand` 的 `dispatch/lease-registry.json` 上签发租约；`msg report` 只是知会，不能替代互斥；
- 新增 `aw.py lease request|grant|renew|release|list|show`：写 demand 走 fetch → 临时 worktree 重读 → commit → push 的条件竞争，冲突自动重算；同一 REQ 只能有一个 active lease，同一 BA 只能持一个；
- `claim next/take/adopt` 在团队模式下强制 `--lease`，校验 lease id、REQ、agent、分支和有效期；认领记录与 `feature-meta/manifest.json` 写入 `lease_id/fence/expires_at`；`claim release` 同步释放租约；
- MCP 新增 `lease_*` 与 `claim_adopt`，`claim_next/take/adopt` 接受 `lease` 参数；
- Planner/BA 角色、concurrency、messaging、SKILL 与 `dispatch-rules` 模板同步；single 模式仍不做跨机 claim；
- 版本 2.12.0。

## [2.11.0] - 2026-12-22

### 新增：分支与 CI/CD 门禁

- 新增 `references/lifecycle/ci-cd.md`：代码远端写入权、集成分支、推送/合并固定顺序、bridge 子流水线判定、CI 重试纪律、环境映射和交付报告；
- 新增 `assets/templates/ci-policy.md.tpl`：项目特有的必过 job、环境分支、生成物、迁移和权限断言写进 `BA/plan/ci-policy.md`，不污染通用规则；
- Planner/BA 角色、状态机门禁、release/cleanup 文档对齐：代码分支 push/MR/合并/远端删除归 Planner，BA 只交分支与 HEAD；CI 绿必须含全部 bridge 子流水线；
- 版本 2.11.0。

## [2.10.2] - 2026-12-21

### 修复：single bus 首轮逐条 git show，扫描慢到分钟级

- `aw_single._bus_messages()` 改为一次 `ls-tree` 取 blob sha，再用单次 `cat-file --batch` 读取；
  不再对每条消息执行 `git show <ref>:<path>`；
- `yf-anspire-cn` 的 1477 条 bus 消息：`bus log` 从分钟级（逐条约 0.26s/条）降到约 1.4s；
- 补 `test_bus_messages_batch_many`，覆盖多消息、换行和中文正文；
- 版本 2.10.2。

## [2.10.1] - 2026-12-21

### 修复：git 超时只杀直接子进程，watcher 永久卡死

- `aw_core.run_process()` 统一处理超时：Windows 用 `taskkill /F /T`、POSIX 用独立进程组杀整棵进程树；
- 输出改落临时文件，不再用 `stdout=PIPE` 排空，避免 git 派生的 ssh 占据管道导致永久等待 EOF；
- `aw_core.git()`、`aw_single._git_raw()`、`aw_mcp.run_aw()` 统一走该路径；
- 补齐超时杀死持有管道孙进程的回归测试；
- 版本 2.10.1。

## [2.10.0] - 2026-12-21

### 缺陷台账

- 新增 `references/global/bugs.md`：缺陷登记、级别、状态、写入权与门禁；
- workspace 台账位于 `BA/bugs/`，single 位于 `<docs_root>/bugs/`；包含 `buglist.md` 和每个 `BUG-xxx-{slug}/bug.md`、`evidence/`；
- **QA 维护内容，BA 提交**：不改变 `demand` 分支单一提交者；QA 仍不直接 commit；
- P0/P1 门禁：当前 REQ 未关闭 P0/P1 不能进入已验证/合并；发布前全局无未关闭 P0/P1；
- 模板：`buglist.md.tpl`、`bug.md.tpl`；status 模板增加“未关闭 Bug”字段；
- `init` 创建 `BA/bugs/buglist.md`，`upgrade` 检测补齐；workspace / single 文档、角色与测试同步；
- 版本 2.10.0。

## [2.9.3] - 2026-12-21

### 开源协议元数据对齐

- LICENSE 已更新为 MIT + NO CLAUDE License（MITNC-1.0 / SPDX LicenseRef-MITNC-1.0）；
- plugin.json 的 `license` 从 `MIT` 改为 `LicenseRef-MITNC-1.0`；
- README 的 License badge 与末尾 License 链接改为 MITNC-1.0；
- 无代码变化，版本 2.9.3。

## [2.9.2] - 2026-12-21

### 修复：single presence 把 session map 当会话记录

- `_update_presence()` 扫描 `.aw/sessions/*.json` 时跳过 `*.map.json`；
- 补齐 `tests/single` 用例：map 文件不应出现在 `presence` 输出；
- 之前该修复只存在于本机全局 skill，仓库落后；现已收口到仓库，版本 2.9.2。

## [2.9.1] - 2026-12-16

### 重构：抽 `aw_core.py`，两个后端共用底层件

- 新增 `scripts/aw_core.py`（345 行）：`AwError`、`FileLock`、控制台、JSON 原子写、
  `git()`、remote 归一、`project_identity`、`session_index_path`、MQTT 客户端、
  `cmd_lint` / `cmd_path`；
- `aw_workspace.py` 5620→5389、`aw_single.py` 2094→1911：删掉各自副本，改走 core；
  有语义差异的 `claim` / `msg` / `handoff` / `init` 仍留在后端；
- `cmd_lint` / `cmd_path` 的重复实现收口（此前 workspace 用 `repo_root()`、single 用
  `config["code_root"]`，已分叉）；`git` 失败信息统一带 exit code 与 stderr；

### 修复：子 agent 会话抢走 OMP 唤醒

- 现象：agent 起过一次 `task` 子 agent 之后，`.aw/wake/<agent>.json` 有新消息也唤不醒主会话；
  omp 日志是 `agent.continue skipped … reason="session-unavailable"`；
- 根因：omp 为同进程内的每个子 agent 会话重跑扩展工厂，`AW_AGENT_ID` 原样继承；旧的
  `aw-wake` 按 agent 单实例，子会话实例 dispose 掉主实例、写共享 seen 文件，再把 steer
  打进随后销毁的子会话，主会话既收不到也不再被投递；
- 修复：轮询器改由 `session_start` 安装，`ctx.agent.kind !== "main"` 直接跳过、不碰已有实例；
  日志新增 `session=` 与 `skip not-main`；

### 修复：子 agent 消费父会话的消息

- 现象：omp 的 `task` 子 agent 与父会话同进程，env 里没有 `AW_SUBAGENT` / `AW_NO_MSG`，
  `_reject_subagent()` 全程不触发；子 agent 的 `msg inbox` 会推进父 agent 的读游标；
- 判定：`PI_SESSION_FILE` 落在 `*.jsonl` 目录下（`<主会话>.jsonl/<Name>.jsonl`）即子会话；
  `AW_SUBAGENT` 仍优先；
- 修复：`msg` / `watch` / `claim` / `agent`（single 另含 `whoami` / `queue` / `bus` /
  `handoff` / `resume`）对这些调用返回 `SUBAGENT_NO_*`；子会话不再改写
  `sessions/<agent>.json` 与权威映射，避免把 session_id 改成子会话后唤醒插件自禁；
- MCP 侧无解：`aw_mcp.py` 由 harness daemon 拉起，进程 env 固定，拿不到调用方会话；
  该路径仍靠协议约束，`AW_FROM_MCP=1` 已阻断映射写入；

### 文档与自检

- `references/single/roles/*.md` 标注为 single 变体（通用契约以 `references/roles/` 为准），
  SKILL.md 指向改为“只写差异”；
- 新增 `tests/test_docs.py`：plugin.json / SKILL.md / CHANGELOG 版本一致、SKILL.md 引用文件存在、
  single 变体有标注且都有通用角色；
- 新增 `tests/test_mcp_cli.py`：每个 MCP tool 拼出的 argv 必须落在真实 CLI 命令面上
  （校验命令路径与 `--flag`，不假设 MCP 能拿到 agent id）；
- 修正 single 的 `--staged` 注释检查用例：必须在 git 仓库内跑（`local-root` 本身不是仓库）；
- 文档：`references/global/agent-plugins.md` 写明“只有主会话持有唤醒权”、omp 不会热重载扩展、
  子会话判定方式；`references/global/messaging.md` 写明子会话判定与 MCP 限制；版本 2.9.1。

## [2.9.0] - 2026-12-16

### 归一化 OMP 唤醒插件

- 新增统一 `agents/omp/aw-wake.ts`：MCP notification + .aw/wake 文件双来源，按消息 id 去重；
- workspace / single 共用同一插件，保留角色、subagent、session map、single owner 过滤；
- 旧 `aw-bus.ts` / `aw-single-wake.ts` 退役；日志统一 `aw-wake.log`；
- 更新 OMP/消息文档；版本 2.9.0。

## [2.8.0] - 2026-12-03

### Rust 构建要求：sccache + cargo-sweep

- Rust 构建必须设置 `RUSTC_WRAPPER=sccache`，CI 缓存 `SCCACHE_DIR` + `target`；
- 构建前/定时执行 `cargo sweep --time 7`，禁止和构建并行，不用 `cargo clean` 代替；
- dev-standards 与 lint-profiles 同步；版本 2.8.0。

## [2.7.1] - 2026-12-03

### 修复合并版 single 文档残留

- 合并版 references/single/workflow.md 删除“同一个 agent 可以切换角色”的旧说法；
- 与旧 single 0.7.0 的“实现类必须 spawn”保持一致；
- 版本 2.7.1。

## [2.7.0] - 2026-12-03

### 修复：BA 又自己实现、不 spawn

- 清除文档里“再 claim / 实现”的错误措辞，统一为“claim / 派单”；
- session-budget 区分实现类与非实现类：实现类必须 spawn，单文件/10 轮内不是例外；
- BA 角色与 SKILL 增加硬规则；触发词排除项明确“仅指没有 BA 角色的单 Agent”；
- 版本 2.7.0。

## [2.6.0] - 2026-12-02

### 新增 Lint Profiles

- 新增 `references/global/lint-profiles.md`：JS/TS、Python、Go、Rust 的 minimal / strict 基线与 CI 命令；
- 规则仍由 ESLint / Ruff / golangci-lint / clippy 执行，不复制进 aw.py；
- dev-standards 与 SKILL 增加入口；版本 2.6.0。

## [2.5.0] - 2026-12-02

### 补全 Rust 语言规范

- dev-standards 增加 Rust：clippy/fmt、嵌套块注释、`///` / `//!` 文档注释、`// SAFETY:`、unsafe/transmute/wrap 规则；
- 注释门禁支持 Rust 嵌套 `/* */`，允许公开文档注释和 `// SAFETY:`；
- 增加 Rust 注释测试；版本 2.5.0。

## [2.4.0] - 2026-12-02

### 新增：注释门禁与 pre-commit

- `aw.py lint comments [paths] [--staged]`：Python/JS/TS/Go 等注释检查；
- `aw.py hook install --pre-commit` / `hook status --pre-commit`；
- workspace 钩子装 workspace 仓库；single 钩子装 code_root 的 git 仓库；
- 支持 worktree：`--staged` 用当前 git worktree 的 index；
- 新增 workspace/single 测试；版本 2.4.0。

## [2.3.0] - 2026-12-02

### 吸收开发规范：无注释、原生 Lint、交付纪律

- 新增 `references/global/dev-standards.md`：默认无注释、语言原生 Lint、注释删除例外、高危 API、目录边界、检查钩子；
- 新增 `references/global/delivery.md`：非代码四段式、不矫枉过正、风险分级评审、Token 止损；
- Dev/QA 角色增加无注释、原生 Lint、高危 API 检查；BA/Planner 增加四段式交付；
- SKILL 硬规则与 README 同步；版本 2.3.0。

## [2.2.1] - 2026-12-01

### 优化 SKILL 触发词

- description 增加多 Agent / worktree / claim / handoff / WIP=1 / MCP / bus / MQTT / 发布回滚等触发词；
- 明确 single 双仓场景与不适用范围，降低普通单 Agent 任务的误触发；
- SKILL 增加“什么时候用 / 什么时候不用”。

## [2.2.0] - 2026-11-26

### 统一入口：只记 aw.py

- 新增 `scripts/aw.py` 自动路由，按 `.aw/config.json` / 布局选择 `aw_workspace.py` 或 `aw_single.py`；
- 原 workspace 入口移动到 `scripts/aw_workspace.py`，single 入口保留 `aw_single.py`；
- single 文档和 README 统一改用 `aw.py`，降低 agent 用错脚本的概率；
- 新增 dispatcher 测试；版本 2.2.0。

## [2.1.0] - 2026-11-26

### 新增：workspace claim adopt、写入路径检查、通信层索引

- workspace 新增 `claim adopt REQ --branch feature/REQ`，保留孤儿 worktree 的未提交改动；
- workspace / single 新增 `path check <path>`，写入前可校验是否越出项目根；
- 新增 `references/comm/README.md`，明确 Communication Port 与 Transport Adapter 边界；
- 补充 adopt / path 测试；single 全量测试保持通过。

## [2.0.0] - 2026-11-26

### 合并：一套 skill、两个模式

- workspace 与 single 合并到同一个 skill；`scripts/aw.py` / `scripts/aw_single.py` 两个运行时并存；
- 根 `SKILL.md` 改为模式路由，single 文档进入 `references/single/`；
- 新增 `references/roles/subagent-contract.md`，统一子 Agent 的收消息/claim/探索/写入边界；
- single 文档改为引用共享的 testing / session-budget / exploration / task-sizing / handoff；
- 版本升到 `2.0.0`。

## [Unreleased]

### 新增：BA 接用户任务先报备

- 新增 `aw.py msg report`：有 active Planner 只发 Planner，没有则广播 `all`；
- 新增 MCP `msg_report` 工具；
- BA 角色、messaging.md、SKILL 命令表同步；
- 默认 `fyi` / `expect=none`，报备不是 claim 前置门禁，但必须先记录；版本 `1.53.4`。

### 新增：子 Agent 消息隔离（三层）

- OMP `aw-bus` / `aw-single-wake` 增加 `AW_SUBAGENT` / `AW_NO_MSG` / role / recipient / authoritative session 过滤；
- `aw.py` 的 `msg` / `watch` / `claim` / `agent` 对子 Agent 返回 `SUBAGENT_NO_*`；
- `aw_mcp.py` 通知增加 `repo` 字段，供 extension 校验 session map；
- BA spawn 子 Agent 时注入 `AW_SUBAGENT=1` / `AW_NO_MSG=1` / `AW_ROLE`；
- 新增子 Agent 消息隔离测试；版本 `1.53.3`。

### 新增：写入目录限定（工具无关）

- 所有写文件必须落在项目根 / 当前 worktree 内；临时文件固定 `.aw/tmp/`，导出/截图/日志固定 `.aw/exports/<REQ>/`；
- 禁止写盘根、`C:/tmp`、`D:/tmp`、`%TEMP%`、Desktop、Downloads，禁止用 `..` 逃逸；
- 工具必须用系统临时目录时，显式改 `TMP/TEMP/TMPDIR` 或复制回项目内并清理；
- `paths.md` 新增“写入边界与导出目录”，BA/Dev/QA 角色与 SKILL 硬规则同步；版本 `1.53.2`。

### 修复：watcher 因单次 git fetch 超时退出

- `aw_single.py`：`git()` 捕获 `subprocess.TimeoutExpired`，转为 `ToolError`，不再让异常穿透；
- `aw_single.py`：watcher 每轮包 `except Exception`，失败只记 warn + traceback，继续下一轮；
- 心跳每轮必写，失败不会停止心跳；连续失败按 1/10/100 次限流日志；
- `aw.py`：常驻 watcher 外层增加重启保护，单次异常不再直接退出；
- 新增 `test_git_timeout_raises_tool_error`；single 全量 24 tests OK，workspace watch 测试 3 tests OK。

### 新增：任务预检与开工自检（工具无关）

- 新增 `references/global/task-sizing.md`：BA 负责任务大小/切片/预算，子 Agent 只做开工自检；
- 大任务信号：跨 3+ 模块、8+ 文件、DB+API+UI、说不出改哪些文件 → 先 Explore 或拆切片；
- 子 Agent 自检：evidence 对 HEAD、入口存在、测试命令可执行；失败返回 `EVIDENCE_STALE` / `TASK_TOO_BIG`；
- 预算：20/30–40 轮、6–8 万/10 万上下文、**第一次 compaction 就停**；
- SKILL 新增硬规则 #20，BA/Dev/QA、session-card、session-budget 同步；版本 `1.53.0`。

### 新增：探索权唯一（工具无关）

- 新增 `references/global/exploration.md`：BA 只做业务探索，Explore/Dev 是代码探索唯一 owner；
- Fresh 子 Agent 默认零上下文，任务卡必须带 evidence（已确认/待验证/不要重读）；
- 不允许 BA 深读一遍、子 Agent 再重读一遍；QA 验证 diff/AC，不重新探索架构；
- 新增 `assets/templates/exploration-evidence.md.tpl`，session-card 增加探索 owner/evidence/不要重读；
- 更新 BA/Explore/Dev/QA 角色、SKILL、session-budget；版本 `1.52.0`。

### 新增：会话换班 handoff / resume（工具无关）

- `aw.py agent handoff`：收集未读/待回复消息、claim、session，写 `.aw/handoff/<agent>.json`；
  保留 claim、停止旧 session、清 `msg-notified`，不推进已读；
- `aw.py agent resume`：同一 `AW_AGENT_ID` 的新会话读取 handoff，打印 claim/未处理消息/下一步；
- 新增 `references/global/handoff.md`，说明 agent_id / session / inbox / claim 的状态边界与常见错误；
- SKILL、Planner/BA 角色文档补充换班命令；版本 `1.51.0`。

### 新增：会话与子 Agent 预算（工具无关）

- 新增 `references/global/session-budget.md`：会话轮数 / 上下文 / 子 Agent / 模型路由 / 停止条件 / 度量；
- 主会话默认 ≤60 轮 / 8 万上下文，硬上限 100 轮 / 10 万；到阈值 handoff 换新会话；
- 每个 REQ 最多 2–3 个子 Agent；没有 diff 预期的任务不 spawn；
- 探索 / 文档 / status 使用低成本模型，复杂实现 / 关键 review 才用强模型；
- 新增 `assets/templates/session-card.md.tpl`，BA/Planner 派单时附会话任务卡；
- 更新 `SKILL.md`、Planner/BA/Dev/QA 角色文档与 testing.md 交叉引用。

### 新增：测试克制规范（按风险测，不按覆盖率测）

- 新增 `references/global/testing.md`：测试预算、选层、停止条件、失败分诊、三档执行、测试审计与度量；
- Dev：默认只跑 fast / related，不默认跑 full；每任务新增测试 ≤3；Bug 修复 1 条回归；重构 0 条；
- QA：full 只在 merge 前跑一次；新增测试审计（慢/重复/实现耦合/flaky），不替 Dev 补测试；
- BA：验收标准增加风险、验证层级、是否自动化、最便宜的验证；
- 更新 `roles/dev.md`、`roles/qa.md`、`roles/ba.md`、`acceptance.md.tpl`、`verification-report.md.tpl`；
- 删除“整体覆盖率 ≥80% / 关键模块 ≥90%”这类 agent 目标，改用变更行覆盖或风险覆盖。

### 新增：workspace 模式接入消息通道（本地 inbox + bus + MQTT）

- `msg send` 先写 `.aw/inbox/<agent>/<id>.json`，再 publish MQTT（可选），最后写 bus 审计；
  `msg inbox / wait / watch` 读取 bus + 本地 inbox 并集，按 id 去重；
- `transport.mode` 支持 `auto / mqtt / bus / local`；默认 `auto`：没有 MQTT 配置时行为与旧版一致；
- MQTT：paho-mqtt 2.2.0 vendor（`skills/agent-workspace/vendor`），topic
  `aw/v1/<project>/agent/<agent>/inbox|presence`，QoS 1，presence retained；
- `aw.py watch` 配了 MQTT 时实时订阅，未配置时仍轮询 bus；断线自动降级；
- 新增 `aw.py transport status/set/test`、`aw.py agent presence`；
- 新增 `references/global/transport.md`，更新 `messaging.md / trigger.md / mcp.md`；
- 测试覆盖 local 模式、本机 inbox、auto 降级、presence、transport 配置。

### 变更：single 模式移到独立仓库

- 移除 `skills/agent-workspace/single/` 子树（原 `9badcf4` 的整体复制合并）；
- single 模式保留在独立仓库 `agent-workspace-single`，与本 skill 的 workspace 模式分开维护；
- 本 skill 只保留 workspace 模式；消息通道语义两边一致。

### 新增：全局 `--repo`，一个 MCP 服务多个项目

- `aw.py` 新增全局 `--repo`（也可写在子命令后）；不传时行为与原来完全一致；
- 校验：目录存在、能解析 git 根、根下有 `.aw`，否则 exit 2 且 stderr 带传入路径；
- `repo_root()` 支持模块级仓库覆盖，worktree 仍折回主仓库根；
- MCP 每个工具新增可选 `repo`，透传为 `aw.py --repo <R> --agent <A> --session <S> <子命令>`；
- 文档补充“一个 MCP 服务多个项目”及 cwd 安全默认值说明。

### 文档：DSH aw-wake 多仓库与 map 契约

- 说明 `repoRoot` / `repoRoots` 可选，仓库由会话 cwd 向上最多 6 层自动发现；
- 补 multi/single、桌面版 DSH 环境变量、单实例多仓库说明；
- 补会话解析顺序、map 形状校验 reason、陈旧提示与 routes 排查表；
- 记录当前实现与 ADR v6 的差距：形状校验与 stale_hours 尚未落地。

## [1.46.1] - 2026-11-11

### 降级：MCP `agent_whoami` 明确为身份检查

- MCP `agent_whoami` 改为走 `agent whoami --json`；
- 返回新增 `session_source` / `session_authoritative`；
- 无真实会话时明确 `session_source: mcp`、`session_authoritative: false`；
- 工具描述改为：MCP 会话不是权威 session，真实 session 用 CLI 或传 `session`；
- 文档增加 `agent_whoami` 边界说明；CLI 文本输出不变。

## [1.46.0] - 2026-11-11

### 修复：watcher 启动、异常日志、bus fetch、映射冲突

- `watch --ensure` 等待窗口 5s → 20s，并同时检查子进程 pid；
  watcher 在首次 fetch 前先写 pid/心跳，避免启动期被误判 STOPPED；
- Windows detach 尝试 `CREATE_BREAKAWAY_FROM_JOB`，Job 不允许时回退；
- `_watch_loop` 增加顶层异常捕获，异常栈写 `.aw/watch.err.log`；
- `_bus_fetch` 失败重试一次，仍失败时 stderr 提示 `stale`，不再静默读旧 ref；
- 同一 `session_id` 被另一个 agent 占用时，`by-session` 不覆盖，
  当前 map/`session` 写 `session_authoritative: false` 并 warn（ADR #11）；
- 文档：agent-plugins 补 map → legacy → config → cwd 解析顺序与 debug `map` 字段；
  trigger 补 watch.err.log、breakaway 与计划任务建议；
- `agents/dsh/aw-wake` 纳入多 agent 模式（single/multi、按 map 路由、cwd 仅 single 兜底）；
  该目录此前已有未提交改动，本次一并审阅、语法检查后纳入。

## [1.45.0] - 2026-11-11

### 新增：会话↔agent 映射 v3

- `session_authoritative`：真实来源为 `true`，`generated` / `mcp` 为 `false`；
  generated 不覆盖真实 `session_id`，`session_id` 永不为空；
- 映射升级到 `map_version: 2`：
  - `sessions` 保留最近 8 条；120 分钟内出现不同 `session_id` 追加并 warn；
  - `session_id` 未变 60 秒内不重复写；
  - 节流/写入门控只对 `agent` / `claim` 命令生效；
- 新增反向映射 `.aw/sessions/by-session/<sha256(session_id)[:16]>.json`：
  - 只写 `session_authoritative=true` 的真实 id，`proc-*` 不写；
  - 最多 500 条 / 保留 7 天，写满清理最旧；
- `--session` 的 `session_source` 记为 `--session`；
- `aw.py agent whoami --session <SID>` 可用反向映射解析 agent；
  `--json` 新增 `resolved_by`（`session-map` / `identity`）；
  - 未显式 `--agent` 时，反向映射优先于 `AW_AGENT_ID` / 终端绑定；
- MCP 调用带 `session` 且无显式 `agent_id` 时，同样用反向映射兜底；
- MCP 无真实 session 时写 `session_source: mcp`，带 `AW_FROM_MCP=1`，不写映射；
- 文档补充已知限制：MCP 身份是进程/配置级，不是会话级。

## [1.44.0] - 2026-11-10

### 新增：会话↔agent 映射 v1

- `generated`（`proc-<pid>`）不再覆盖真实 `session_id`：
  - 真实记录存在时只更新 `last_seen`，并写 `mcp_session_id`；
  - 无真实记录时才保留 generated 的 `session_id`；
- 新增 `.aw/sessions/<agent>.map.json`（`map_version: 1`）：
  - 只在真实会话来源下写；`pid` 固定 0；
  - `write_json` 原子替换；同 `session_id` 60 秒内不重复写；
  - 写入失败只 warn，不影响命令退出码；
- `session_source` 统一写变量名：`AW_SESSION_ID` / `PI_SESSION_ID` /
  `DSH_SESSION_ID` / `CLAUDE_SESSION_ID` / `session-arg` / `generated`；
- MCP `run_aw()` 带 `AW_FROM_MCP=1`，不写 map；新增可选参数 `session`
  透传 `--session`；工具名/参数/返回结构不变；
- `agent bind` 成功后刷新会话记录与映射；
- 文档：concurrency / mcp 增加映射契约；README 增加 session map v1；
- 测试：generated 不覆盖、MCP 5 次调用不改变 map、双 agent 独立 map、
  换会话更新、MCP `session` 参数不写 map。

## [1.43.0] - 2026-11-10

### 新增：omp / pi / DSH 唤醒插件

- `agents/pi/agent/extension/aw-bus.ts`：监听 MCP `notifications/message`，
  通过 `pi.sendUserMessage` 把 bus 消息变成一次会话轮次
  - 日志路径跨平台：`~/.omp/logs/aw-bus-bridge.log`，可用 `AW_BUS_LOG` 覆盖
  - 按 id 去重；不发回复、不改认领
- `agents/dsh/aw-wake/`：轮询 `.aw/wake/<agent>.json`，调用 `agent.followup()`
  - 配置改为 `!!js process.env.AW_REPO_ROOT` / `AW_AGENT_ID`，不再写死测试路径
  - 按 cwd 匹配 DSH 会话；`minIntervalMs` 限流；seen 状态防重放
- 新增 `references/global/agent-plugins.md`：安装、环境变量、自证日志、故障排查
- README / SKILL 路由补充插件入口；自测数更新为 91

## [1.42.1] - 2026-11-10

### 修复：MCP `msg_send` 的 `reply_by` 参数映射

- `build_argv` 不再把下划线直接拼进 flag：`reply_by` → `--reply-by`
- 同时接受 camelCase `replyBy`（部分 agent 会这么传）
- 新增用例：snake/camel 两种写法都必须成功，且不得出现 `unrecognized arguments`

## [1.42.0] - 2026-11-10

### 变更：session 显式优先 + 来源可审计

- 新增全局 `--session`：`--session` > `AW_SESSION_ID` > `PI_SESSION_ID`
  > `DSH_SESSION_ID` > `CLAUDE_SESSION_ID` > `proc-<pid>`
- `.aw/sessions/<agent>.json` 新增 `session_source`
  （`session-arg` / `env:PI_SESSION_ID` / `generated` …）
- 兜底从随机串改为 `proc-<pid>`，审计可区分“真会话”和“临时兜底”
- MCP `run_aw()` 透传 PI/DSH/CLAUDE session，并写 `AW_SESSION_SOURCE`；
  不再用 `setdefault` 覆盖已有 `AW_SESSION_ID`
- `initialize` capabilities 增加 `logging: {}`（发 notifications/message 前先声明）
- 同一 agent 换 session 时，旧认领标记 `superseded`，保留不退队列；
  `claim doctor` 增加 `superseded-session` 报告项
- 文档：identity / concurrency / mcp 同步 session 优先级与 omp/DSH 配置
- 修复通知 seed 竞态：initialize 前同步 seed，避免新消息被当成历史
- `msg-notified` 锁超时 10s → 60s，避免并发 `--once` 在高负载下误报 TimeoutError

### 测试

- 新增 `--session`、PI 环境、generated、MCP 首次调用写 session、superseded 认领用例

## [1.41.0] - 2026-11-10

### 新增：MCP 首次调用绑定身份（来自 omp 实现，已校验）

- 没有 `AW_AGENT_ID` 时，首次 `tools/call` 的 `agent_id` 绑定为本进程通知身份
- 一个进程只绑定一个身份；后续调用带别的 `agent_id` 只影响该次调用，不改绑
- 有 env 身份时优先使用 env；通知线程据此启动
- 配置示例去掉 `AW_AGENT_ID`：同一项目多个 BA 可共用一份配置
- 新增 `tests/test_aw_mcp.py`：env 绑定、首次调用绑定、无身份不通知、换身份不改绑

### 修复

- 新增测试的 Windows 管道读取改为单 reader 线程（`select` 不支持管道）
- 测试进程显式 UTF-8，避免 GBK 解码错误

## [1.40.0] - 2026-11-10

### 变更：MCP 主动通知默认开启

- `aw_mcp.py` 默认启动通知线程，不再要求 `AW_MCP_NOTIFY=1`
- 关闭方式：`AW_MCP_NOTIFY=0` / `false` / `off`，或启动参数 `--no-notify`
- 配置只需 `AW_AGENT_ID`；watcher 用 `aw.py watch --ensure --wake-dir .aw/wake`
- `mcp.md` / `trigger.md` / `SKILL.md` / `onboarding.md` 同步默认值与启动步骤

## [1.39.0] - 2026-11-10

### 新增：MCP 主动通知（notifications/message）

- `aw_mcp.py` 支持 `AW_MCP_NOTIFY=1` / `--notify`
- 后台线程 tail `.aw/wake/<agent>.json`（或 `AW_WAKE_DIR`），新消息发 `notifications/message`
- initialize 之前不发送；启动时 seed，同 id 只通知一次；只带 id/type/from/expect
- stdout 写入加锁，通知与工具响应不会交错
- `mcp.md` 增加「主动通知」；`trigger.md` 说明 watcher → wake → MCP 通知链路
- 宿主不支持通知时，`msg_inbox` / `msg_wait` 仍是兜底

## [1.38.1] - 2026-11-10

### 修复：Windows 下反复弹控制台窗口

- `aw.py` 的 `git()` / `commit-tree` / `taskkill` 子进程加 `CREATE_NO_WINDOW`
- `aw_mcp.py` 调用 `aw.py` 与 `git rev-parse` 时加 `CREATE_NO_WINDOW`
- 修复 detached watcher 每轮 fetch 弹一个 git 窗口的问题

## [1.38.0] - 2026-11-10

### 新增：首个 agent 可幂等启动 watcher

- `aw.py watch --ensure`：没有 RUNNING 就在后台 detach 一个 watcher，立即返回；
  已在跑则输出 `WATCH_RUNNING`，不会重复启动
- `aw.py watch --stop`：停止本机 watcher
- POSIX 用 `setsid`（start_new_session），Windows 用 `DETACHED_PROCESS`；
  agent 退出不影响 watcher，日志在 `.aw/watch.log`
- `doctor` / `onboard` 提示改为「首个 agent 可 `--ensure`，或用 supervisor」
- `trigger.md` 重写「谁启动 watcher」：首个 agent 与 supervisor 两种模式

## [1.37.0] - 2026-11-10

### 新增：watcher 生命周期可见 + wake-dir

- `aw.py watch --status [--json]`：`RUNNING` / `STALE` / `STOPPED` / `UNKNOWN`，
  返回 pid、心跳年龄、interval、wake_dir、已见消息数；非 RUNNING 时 exit 3
- `.aw/watch-state.json` 增加 pid / started_at / interval / last_fetch / last_wake / wake_dir
- `aw.py watch --wake-dir .aw/wake`：命中消息写成 `.aw/wake/<agent>.json`，
  供 MCP 转通知；fetch 仍只有每机器一份
- `aw.py doctor` 增加 watcher 行；未运行时 WARN
- `aw.py onboard` 增加 watch 状态，未运行时给出 supervisor 启动建议
- `trigger.md` 新增「谁启动 watcher」「如何检查」「与 MCP 通知的关系」

## [1.36.0] - 2026-11-04

### 新增：单 agent 收件箱监听（`msg watch`）

- `aw.py msg watch --once --json`：扫一轮即退出，有消息 exit 0、无消息 exit 3，输出走 stdout
- `aw.py msg watch --interval N`：常驻监听；`--watch-timeout` 限制运行时长
- 按 `AW_AGENT_ID` 只看自己的收件箱，同机多 agent 各听各的，互不串收
- 通知与已读解耦：watch 只负责叫醒，不消费消息，已读仍由 `msg inbox` 推进
- 常驻首启以当前未读为基线，不补发历史积压；基线不算已通知，存量可用 `--once` 补出
- 同一 agent 并发 watch 时原子领取（`.aw/locks/msg-notified.lock`），同一条消息只投递一次
- 状态按 agent 隔离：`.aw/msg-notified/<agent_id>.json`（`ids` 已通知 / `baseline` 首启基线）
- 与 per machine 的 `aw.py watch` 分工：前者是唤醒器，后者是收件箱监听

### 优化：bus 读取成本

- 读取前先 `git ls-remote` 探测远端引用（~100ms），tip 未变则跳过 `git fetch`
- 增量解析：只解析游标之后的新提交，结果缓存到 `.aw/bus-cache/`，成本与历史规模无关
- `aw.py watch` 每轮轮询同样走探针，不再无条件 fetch

### 修复

- `msg wait` / `msg watch` 的 `--type` 默认值改为空：此前默认只匹配 `fyi`，
  导致 `question` / `blocker` / `contract-change` 永远等不到（`msg send` 仍默认 `fyi`）

## [1.35.0] - 2026-11-04

### 新增：首次接入 onboarding

- `aw.py onboard [--json]`：检查 initialized / mode(local|remote) / team(solo|team) /
  identity / roster / hook / queue，并给出待问用户的问题与下一步命令
- MCP 新增 `onboard` 工具
- 新增 `references/init/onboarding.md`：六个问题（init/migrate、local/remote、
  solo/team、agent 命名、主分支、hook）与三套推荐流程
- SKILL「30 秒上手」改为先 `onboard` 再 `init` / `migrate`

## [1.34.0] - 2026-11-04

### 变更：feature 元数据目录改为可见的 feature-meta/

- `.feature/` → `feature-meta/`：需要提交的目录不再用隐藏名
- `claim` 新建 feature 时写 `feature-meta/manifest.json`
- `verify` 对旧 `.feature/` 只告警；`upgrade` 列出 `git mv .feature feature-meta`
- `contract check` / `load_feature_pins` 兼容旧 `.feature/`
- 文档：layout、state-machine、dev、contracts、concurrency、messaging、upgrade 同步
- `.local/` 仍为隐藏的本地目录，不提交

## [1.33.0] - 2026-10-29

### 改进：expect 语义分级（bus-report change request）

- `msg pending` 按 expect 分栏：`需回复（reply）` / `需回执（ack）`
- 每行标注 `[覆盖默认: fyi 默认 none]`；JSON 增加 `groups` / `override` / `expect_default`
- `--overdue` 不带值：reply 2h / ack 24h；带值：统一阈值
- `msg send` 对 question/blocker/handoff 降级为 ack/none 时在 stderr 提示，不阻断
- `messaging.md` 新增「ack 还是 reply」判断标准

## [1.32.0] - 2026-10-29

### 新增：aw.py schema，阻止 agent 读源码重造 watchdog

- 新增 `aw.py schema`：输出 JSON
  - `mcp_tools`：33+ 个 MCP 工具及参数 schema
  - `cli_only`：init / migrate / upgrade / hook / watch / bootstrap / token 等
  - `rules`：agent 运行时用 MCP、watch 不要自己写
- MCP 新增 `schema` 工具，桌面端 agent 可直接查
- SKILL / README / trigger.md 明确：**不要读 aw.py 源码**，先看 schema

## [1.31.0] - 2026-10-29

### 让 agent 能自己装 hook

- `aw.py doctor` 增加 hook 检查：未安装时 WARN
- MCP 新增 `hook_install` / `hook_status`，桌面端 agent 可以直接调
- `aw.py hook install` 幂等：已安装输出 `ALREADY`
- 旧版 hook（把 `"$@"` 传给 aw.py）会被自动升级

## [1.30.0] - 2026-10-29

### 修复：bus 审计报告里的写入 / 消费 / 重试问题

- 新增 `hook install/status`：写 `.git/hooks/pre-push`，校验 bus 消息格式
  （无头、缺 expect、超长、绝对路径、坏 id、非法 type）
- 新增 `msg lint --rev` 与 `msg doctor`：单条 / 全量校验，doctor 有坏消息时 exit 1
- `load_bus_messages` 不再静默丢弃：解析失败时输出告警并指向 `msg doctor`
- `bus_flush` 幂等：push 失败重试前先查 id 是否已落地，避免重复 id
- `msg pending` 增加 `--overdue N` 与 `age` 列；MCP `msg_pending` 支持 `overdue`
- `msg ack` 自动继承 `thread`（与 reply 一致）
- 文档修正：DSH 新增 MCP 插件必须用 `insert:`，否则 patch 不生效
- messaging.md 增加「写入端校验」

## [1.29.1] - 2026-10-29

### 修复：watch --exec 非阻塞 + 多 agent 说明

- `--exec` 从阻塞 `subprocess.run` 改为 `Popen`：
  拉起 agent 后 watcher 继续监听，不会因 agent 长跑漏消息
- 子进程输出丢弃、独立进程组，watcher 退出不影响 agent
- `trigger.md` 新增「一台 PC 多个 agent」：
  - watcher 是 per repo / per machine，不是 per agent
  - 同仓库 3 个 agent 只需 1 个 watcher
  - 已常驻会话无法注入，需 msg_wait / wake 文件 / 重启
  - 不要与 omp 自带 watchdog 同时跑

## [1.29.0] - 2026-10-29

### 新增：aw.py watch，消息触发替代定时轮询

- 每台机器一个 watcher：`aw.py watch --interval 5`
  - 只 `git fetch bus`，不调用模型、不耗 token
  - 首次启动 seed，跳过历史消息
  - 状态在 `.aw/watch-state.json`，单机文件锁防重复
  - `--json` 每行一条唤醒；`--exec` 拉起对应 agent（env: `AW_WAKE_AGENT` 等）
- 新增 `references/global/trigger.md`：三种触发方式、supervisor 脚本、跨机部署、反模式
- messaging.md §11 从"轮询分档"改为"watcher 优先"，轮询只作兜底
- SKILL / README 工具表补充 `watch`

## [1.28.0] - 2026-10-26

### 修复：next-req 跨机撞号

- `next-req` 不再只读本地 `req-registry.md`：
  - 先 `git fetch origin demand`
  - 合并本地 registry、`BA/demands/REQ-*`、`feature-REQ-*`、feature 分支，
    以及 `origin/demand` 的目录树与 registry
  - 过滤模板里的示例行（`| _（示例）`）
- 新增 `next-req --reserve`：在 demand 上追加占位行并 push；
  非快进自动 fetch 重算，最多重试 3 次
- MCP `next_req` 新增 `reserve` 参数
- 文档：BA 取号改为 `next_req {"reserve": true}`，跨机必须 reserve

## [1.27.0] - 2026-10-26

### 新增：Guide（向导）角色

- 主 Agent，独立于 team 之外：**不注册、不写 bus、不编辑任何文件**
- 面向用户解释：项目现状、进度、功能位置、设计取舍
- 只回答"现在是什么"，不回答"要不要做/先做哪个"
- 新增 `references/roles/guide.md` 与 `com.anspire-open.agents/anspire-open-guide.md`
- README / SKILL 角色表与层级规则同步：主 Agent = Planner / BA / Guide

## [1.26.0] - 2026-10-25

### 新增：角色层级（主 Agent / 子 Agent）

- README 角色表、SKILL 路由表增加「层级」列
- SKILL 新增「角色层级（硬规则）」：
  - 只有 Planner / BA 是主 Agent，由人启动
  - Dev / QA / Deploy / Explore / Notifier 必须由 BA spawn
  - 子 Agent 不直接对用户、不写 bus
  - **BA 不自己实现/测试/部署**（单 BA 模式可兼规划，但不能兼实现）
- 六个角色文档开头加层级声明；BA 硬规则首条明确禁止自己实现

## [1.25.1] - 2026-10-25

### 文档：README 增加 bus 可视化配套仓库

- 新增「配套：bus 消息可视化」：指向
  [agent-workspace-bus-viewer](https://github.com/myg133/agent-workspace-bus-viewer)
- 说明 build / serve / `--remote` 三种用法，以及"只读 bus、不替代 aw.py msg"的边界
- 自测用例数从 42 更新为 61

## [1.25.0] - 2026-10-25

### 新增：欠回复强制门禁

- `claim next` / `claim take`：有 `expect=ack/reply` 未回复时拒绝，exit 4，列出前 5 条
- `agent exit`：有欠回复时拒绝，exit 3；`--force` 可强退
- 新增 `--ignore-pending`（claim）作为显式逃生口
- `stats` 新增 `obligations_pending`（全局未结清消息数）
- MCP：`claim_next` / `claim_take` 支持 `ignore_pending`
- 文档：messaging.md「强制门禁」、BA 硬规则、SKILL 全局规则

## [1.24.0] - 2026-10-25

### 新增：消息反馈义务（expect / pending / reply）

- 消息新增 `expect` 字段：`none` / `ack` / `reply`，默认按 type 推导
- 新增 `reply_by` 可选字段
- 新增 `msg pending`：列出等我还账的消息（expect 非 none 且未回复）
- 新增 `msg reply <id> --body`：自动带 `re` / `thread` / 收件人 / 契约版本
- `msg inbox` / `msg list` / `msg wait` 输出标记 `↩reply` / `↩ack`
- MCP 新增 `msg_pending` / `msg_reply`，`msg_send` 支持 `expect` / `reply_by`
- 文档：messaging.md「反馈义务」、BA 不发呆、Planner 每日清 pending

## [1.23.1] - 2026-10-24

### 消息发送体验

- body 超限报错改为：**当前字数 + 具体落盘建议**（`BA/demands/<REQ>/notes.md`）
- 绝对路径检查跳过 fenced code block，避免日志/代码示例里的 `C:\` 误伤
- `messaging.md` 同步：body 上限、code fence 豁免、名册改为 BA 自注册 + Planner 审批

## [1.23.0] - 2026-10-24

### 新增：stats 统计"每个 REQ 的升级问题数"

- `collect_stats` 解析 bus 上 `type: question` 的消息，按 `ref` 中的 `REQ-xxx` 归组
- 新增字段：`questions_total`、`questions_last_7d`、`questions_by_req`、
  `reqs_tracked`、`questions_per_req`
- 表格输出新增一行 `questions`（总数 / 7 天 / 每 REQ）
- 口径：分母 = 有认领 + 在队列 + 被提问过的 REQ 数
- 文档：`decision-rights.md` §8 度量改为可直接对照 stats 字段

## [1.22.0] - 2026-10-24

### 新增：决策权与升级协议（解决 BA 过度依赖 Planner）

- 新增 `references/global/decision-rights.md`：
  - 决策权矩阵：细节归 BA、顺序归 Planner、范围归用户
  - 只有四种情况可以升级：跨 BA 冲突 / 优先级 / 不可逆 / 文档矛盾
  - 提问必须带 `proposal + default`；没有提案不回答
  - 沉默即同意：Planner 2 小时不回复，BA 按 default 执行
  - 每个 REQ 的 `decisions.md` + Planner 周检
- `roles/ba.md` 新增「默认自决」；需求目录增加 `decisions.md`
- `roles/planner.md` 新增「回答而不是重做」：默认批准 BA 的提案，只在四种情况否决
- 模板：`assets/templates/decisions.md.tpl`

## [1.21.0] - 2026-10-24

### 改为 BA 自注册 + Planner 审批

- `agent register` 不再要求 Planner 令牌：**BA 自己注册自己**
- team 模式（存在带令牌的 active Planner）下，自注册为 `pending`；
  Planner 执行 `agent_activate` 后才 `active`
- solo 模式（无 Planner）直接 `active`
- 重新注册已有名字：需要本人 token 或 Planner token，防止被顶替
- `agent activate/deactivate` 在 team 模式下需要 Planner 令牌
- 发送消息前检查发送者状态：`pending` 直接拒绝
- 文档：BA 增加「注册自己」，Planner §4.1 改为「名册审批（不代注册）」

## [1.20.1] - 2026-10-24

### 文档：三个角色改为 MCP 工具调用

- `roles/ba.md`、`roles/planner.md`、`roles/notifier.md` 的命令示例
  从 `aw.py xxx` 改为 `工具名 {参数}` 形式
- 覆盖 claim / msg / queue / contract / agent / audit / doctor / stats 全部调用
- 唯一保留的 CLI：`agent register --issue-token`（bootstrap / token 是人类的系统外动作）
- 每个文件顶部注明：agent 不要 shell 调 `aw.py`，CLI 等价命令见 mcp.md 对照表

## [1.20.0] - 2026-10-24

### MCP 工具面补齐 + 移除内置 bus-report

- 新增 MCP 工具：`next_req` `msg_list` `msg_flush` `doctor` `stats` `agent_check`
- `mcp.md` 新增「CLI → MCP 对照」：覆盖全部 agent 运行命令，并标注仅 CLI 的人类运维命令
- SKILL 明确：**agent 运行时一律走 MCP**；CLI 只用于 init/migrate/upgrade/bootstrap/token/mcp install
- 移除 `references/global/bus-report.md` 及 SKILL/README 中的 bus-report 条目：
  外部工具不内置进 skill

## [1.19.1] - 2026-10-24

### 文档：消息面板 bus-report

- 新增 `references/global/bus-report.md`：三种形态（build / serve / watch）、
  `--remote` 零 clone、产出文件、时间口径、只读边界
- SKILL 路由表新增「看消息 / 沟通报告」
- `aw.py stats` 末尾提示用 bus-report 看消息
- 不重复实现 HTML 面板：数字归 `stats`，消息归 `bus-report`

## [1.19.0] - 2026-10-24

### 新增：doctor / stats / CI 矩阵 / 抢占式 bootstrap

- `aw.py doctor`：一页聚合 workspace、拓扑、认领、队列、契约、solo/team 模式；有 FAIL 时退出码 1
- `aw.py stats [--json]`：active claims、最老认领/队列、session 存活、消息数、ack 中位数、worktree 数
- `.github/workflows/test.yml`：Ubuntu / macOS / Windows 三平台跑 52 个测试
- `agent bootstrap <name>`：名册为空时抢占式注册第一个 Planner（文件锁防并发）
- `agent register`：名册里存在带令牌的 Planner 时，必须提供 Planner 令牌（`--agent-token`）

### 说明

- bootstrap 只在名册为空时可用；名册非空但没有 Planner 时不会自动放开
- 名册里没有带令牌的 Planner 时，register 保持旧行为（向后兼容）

## [1.18.1] - 2026-10-24

### 文档：Planner 的启用与单人模式

- `planner.md` 新增 §0：
  - 第一个 Planner 的注册方式（名册为空也能注册）
  - 单人 / 单 BA 模式：没有 active Planner 时 BA 可代行规划、直接 `claim take`
  - 从 solo 切到 team 的四步
- `agent roster` 增加 `mode: solo|team` 判定；多个 BA 但没有 Planner 时给出提示
- `agent roster --json` 返回 `{"mode": ..., "agents": [...]}`

## [1.18.0] - 2026-10-24

### 新增：agent 令牌，防止 MCP 冒名

只靠 `agent_id` 是自报的，任何会话都能填别人的名字。现在注册时签发一次性 token：

- `aw.py agent register <name> --issue-token` 生成并打印 `TOKEN <name> <token>`（只显示一次）
- roster 只存 SHA-256 哈希，不存明文
- MCP 调用带 `token` 参数，或设置 `AW_AGENT_TOKEN`；CLI 用 `--agent-token`
- token 缺失/错误 → `BAD_TOKEN`，工具不执行
- `aw.py agent token <name>` 轮换，旧 token 立即失效
- 文档：mcp.md「令牌：防止冒名」、identity.md 注册流程

### 说明

token 仍在该 agent 的上下文里，不能防住"自己人"；它挡住的是**跨会话冒名**。
注册入口本身是信任式的（能写 `BA/plan/agents.json` 才能注册）。

## [1.17.0] - 2026-10-24

### 新增：MCP 工具支持每次调用传 agent_id

桌面端 agent 拿不到 `AW_AGENT_ID`，之前所有工具都会返回 `MISSING_AGENT_ID`。

- 每个 MCP 工具新增可选参数 `agent_id`
- 优先级：调用参数 > 环境变量 `AW_AGENT_ID` > 报错
- 参数会作为 `--agent` 传给 `aw.py`，行为与 CLI 一致
- 返回体里的 `agent` 字段反映本次实际使用的身份
- 文档：mcp.md 新增「没有环境变量时：每次调用带 agent_id」

### 说明

`agent_id` 是自报的，工具只能校验 roster 是否存在且 active，不能证明归属；
多会话共用同一个 MCP 服务进程时，必须每次显式传入。

## [1.16.0] - 2026-10-23

### 新增：bus 写权限限定

- 只有 **BA / Planner** 能执行 `msg send` / `msg ack` / `msg flush`
- 子 agent（Dev / QA / Deploy / Explore / Notifier）调用会被拒绝：
  `bus 只允许 BA / Planner 使用；子 agent 请与你的 BA 交互`
- 角色判定：`AW_ROLE` 环境变量 > roster `role` > 默认 `ba`
- 读取（inbox / wait / show）不受限，供 Notifier 代读
- 文档：messaging.md 新增「谁能写 bus」，五个角色文档补充硬规则

## [1.15.1] - 2026-10-23

### 文档：客户端差异

- `mcp.md` 新增「omp / mcode / DSH」配置对照：文件位置、父键、工具名前缀、env 处理
- 记录两个实测限制：mcode 的 `cwd` 只接受 `./` / `${PLUGIN_ROOT}`；DSH 必须用 `!!js` 转发 `AW_AGENT_ID`
- SKILL 的 MCP 判定改为**后缀匹配**（兼容 `mcp__aw__` 前缀），并说明 DSH 工具命名

## [1.15.0] - 2026-10-23

### 新增：MCP 安装与使用策略

- `aw.py mcp status / install / ensure / print`：检测并写入 Claude Desktop / Cursor / VS Code / Claude Code 配置
- 安装前自动备份原配置；已安装则输出 `ALREADY INSTALLED`
- 生成 `.aw/mcp/aw-mcp.cmd`（Windows）或 `.aw/mcp/aw-mcp.sh`（POSIX）包装器，解决客户端不支持 `cwd`
- SKILL 增加 MCP 使用策略（硬规则）：
  - 工具列表有 `agent_whoami` → 必须用 MCP，禁止 shell 调 CLI（诊断除外）
  - 没有 → 先 `mcp ensure`，再退回 CLI，并提示重启
  - 同一会话不混用 MCP 与 CLI

### 说明

MCP 工具不能热加载，安装后必须重启客户端；“强制安装”指流程强制，不是当前会话即时生效。

## [1.14.1] - 2026-10-23

### 文档：把 MCP 工具写进 SKILL

- `SKILL.md` 增加 MCP 工具分组表（身份/认领/消息/门禁/队列）与统一返回约定
- 明确 `0 / 3 / 4` 是业务正常，只有真正失败才 `isError`
- 明确「能阻塞就不要轮询」，等消息优先 `msg_wait`
- 路由表新增「通过 MCP 调用」一行
- README 测试数从 17 更新为 42

## [1.14.0] - 2026-10-23

### 新增：Linux / macOS 支持

- `scripts/aw`：POSIX shell 启动器（等价于 Windows 的 `aw.cmd`），已做 `sh -n` 语法检查
- `.gitattributes`：强制 `*.sh` / `scripts/aw` 以 LF 检出，避免 Windows 克隆后 shebang 失效
- MCP 文档新增「Linux / macOS」：客户端配置路径、`python3`、`export AW_AGENT_ID`、不支持 `cwd` 时的包装脚本
- `platform-notes.md` 同步 POSIX 启动方式

### 说明

锁实现本来就分平台：Windows 用 `msvcrt.locking`，POSIX 用 `fcntl.flock`；本次补齐启动器与文档。CI 仍未覆盖 macOS/Linux 实跑。

## [1.13.0] - 2026-10-23

### 新增：msg_wait（阻塞等待消息）

- CLI：`aw.py msg wait --timeout 120 --interval 5 [--thread ...] [--contract ...] [--type ...] [--sender ...] [--consume] [--json]`
- 命中返回消息，退出码 0；超时返回 `WAIT_TIMEOUT` / `found:false`，退出码 3
- **默认不消费**（不推进已读），`--consume` 才标记
- MCP 新增 `msg_wait` 工具，服务端阻塞，一次调用替代 24 次 5 秒轮询
- 文档：mcp.md / messaging.md 补充等待与轮询分档

## [1.12.0] - 2026-10-23

### 新增：注册流程进 MCP + 名册发布

- MCP 新增工具：`agent_register` / `agent_activate` / `agent_deactivate` / `agent_publish` / `agent_exit`
- `agent_roster` 改为返回 JSON（`id / role / status / host / session_alive`）
- CLI 新增 `aw.py agent publish`：提交 `BA/plan/agents.json` 并推送到 `demand`，带 pull --rebase 重试
- 名册仍是**仓库内文件**（`BA/plan/agents.json`），保证 agent 之间互相可见；publish 是让跨机可见的关键一步
- 文档补充注册流程：register → publish → pull → roster

## [1.11.0] - 2026-10-23

### 新增：stdio MCP 适配层

- `scripts/aw_mcp.py`：把 `aw.py` 暴露为 17 个 MCP 工具（无第三方依赖）
- 一个 agent 一个进程：`AW_AGENT_ID` 由启动环境注入
- 服务器启动时固定 `AW_AGENT_PID=本进程 pid`、`AW_SESSION_ID=proc-<pid>`，
  **身份与进程绑定，不再依赖 session_id 关联**
- 工具返回统一 JSON（`ok / exit_code / stdout / stderr / agent`），
  0/3/4 视为业务正常，只有真正失败才是 `isError`
- 参数 schema 覆盖枚举与必填项，agent 不需要读源码
- 文档：`references/global/mcp.md`

### 说明

MCP 只做调用面，逻辑仍全部在 `aw.py`；CLI 保留，供 CI、脚本与不支持 MCP 的客户端使用。

## [1.10.0] - 2026-10-23

### 新增：Agent 名册 + 收件人校验 + 退出机制

**问题**：Planner 会自己造 agent 名字，给根本没注册过的 agent 发消息。

- 名册 `BA/plan/agents.json`（随 demand 分支跨机共享）
- `aw.py agent register <name> [--role ba]` / `agent roster` / `agent activate|deactivate`
- `msg send` 校验收件人：必须已注册且 active；`all` / `role:x` 要求至少一个 active
- 未注册直接拒绝并列出可用名字；应急 `--force` 可绕过
- `aw.py agent exit`：session 置 offline、解绑终端；有认领时拒绝（`--force` 强制，认领变死会话）
- `agent whoami` 增加 roster 状态

### 说明

- 未配置 roster 时保持向后兼容（不拦截）；建议项目一开始就建立名册。
- exit 是会话级，deactivate 是名册级：收工用 exit，长期离岗用 deactivate。

## [1.9.0] - 2026-10-23

### 新增：终端锚点绑定，修复 agent 身份漂移

现象：长会话里几个 agent 忘了自己叫什么，同一 agent 在不同命令用了不同名字，认领与消息串位。

根因：身份只存在于"模型记忆 + 环境变量"，而上下文会压缩、工具又注入不了环境变量。

修复：

- 身份解析新增第三层：**终端锚点**（`WT_SESSION` / `TERM_SESSION_ID` / `TMUX_PANE` / `SSH_TTY` / `TTY`）
- 首次带 `--agent` 时自动把当前终端与该名字绑定；之后不带参数也能识别
- `aw.py agent bind <name> [--force]` / `agent unbind` 显式管理
- **同终端换名直接拒绝**，这是防漂移的关键
- `--no-bind`：一个终端跑多个 agent 时跳过绑定，每次显式带名字
- `agent whoami` 显示 `source`（--agent / env / terminal）与当前锚点

文档：`references/global/identity.md` 重写，含漂移后的修复步骤与限制。

### 修复

- **并发写同一 JSON 冲突**：`write_json` 的临时文件名改为「进程号 + 随机」，修复 Windows `WinError 32`
- **绑定读写竞态**：`identities.json` 的读-改-写加锁，避免并发丢失绑定
- **并发建 worktree 失败**：`git worktree add` 用项目锁串行化（.git/worktrees 锁竞争）
- **消息顺序**：改为 bus 提交顺序（旧→新），不再按时间戳排序；同一秒内的消息也能正确分页

## [1.8.1] - 2026-10-22

### 修复：消息与 manifest 泄露本机路径

- `msg send` 现在校验 `ref` 与 `body`，拒绝 `C:\...`、`/Users/...`、`/home/...`、UNC 等绝对路径
- `<repo-root>/...` 会在发送时归一化为仓库相对路径（`BA/contracts/...`）
- `.feature/manifest.json` 的 `demand_dir` 改为仓库相对路径，不再写入本机绝对路径
- 文档补充「消息里的路径约定」

原因：消息跨机器读（Mac 没有 `C:\`），且绝对路径会把用户目录、机器名与项目布局写进 bus 历史。

> 旧的 `.feature/manifest.json` 不会被自动改写；如果里面有绝对路径，手工改成 `BA/demands/...` 即可。

## [1.8.0] - 2026-10-22

### 新增：Planner 角色（总规划 / 设计 / 协调）

在 BA 之上增加一层规划角色，回答"做什么、先做什么、边界在哪"。

- `references/roles/planner.md`：定位、与 BA 的分工、`BA/plan/` 目录、节奏、容量指标、反模式
- `com.anspire-open.agents/anspire-open-planner.md`
- 写入权：Planner 只写 `BA/plan/` 与 `BA/decisions/`；不写需求、不改状态、不领 feature、不派单
- 8 个 BA 的容量管理：队列长度、认领等待、ack 中位数、返工率
- SKILL 路由表与硬约束同步更新（六个角色）

### 说明

Planner 目前是"纸面角色"：规范与定义已就位，尚未在真实流程中跑过完整周期。

## [1.7.1] - 2026-10-22

### 修复：消息游标会吞消息

- **根因**：旧实现用 `(at, id)` 时间游标。发送端时钟偏慢、或消息重试后补推，
  到达时 `at` 早于游标，就被判定为"已读"，**静默跳过**。
- **改法**：已读状态改为 **消息 id 集合**（`.aw/msg-read/<agent_id>.json`），与时间无关；
  旧游标首次运行自动迁移成等价 id 集合。
- `inbox` 与 `--limit` 现在取**最旧的 N 条**，且只标记真正显示过的，不再出现"只显示最新、旧的永久丢失"。
- `msg flush` 在无 remote 的仓库返回 0（此前误报 exit 3）。

### 说明

- 已读状态是**本机**的（`.aw/`），不随 git 同步；不同 `agent_id` 的已读集合互不影响。
- 同一 `agent_id` 共享一份收件箱，因此 Notifier 必须用 `--no-advance`。

## [1.7.0] - 2026-10-22

### 新增：强制人工指定 agent 名称

- 名称优先级：`--agent <name>` > `AW_AGENT_ID` > **硬失败**
- 没有名称时所有子命令 `exit 2`，输出 `MISSING_AGENT_ID` 与"询问用户后重试"的指令
- **不再自动生成名字**：共享目录下无法可靠区分会话，自动生成会导致重启换名、认领漂移
- `--agent` 可写在子命令前或后：`aw.py --agent ba-1 claim next` / `aw.py claim next --agent ba-1`
- `aw.py agent whoami` 显示 agent_id / session / 名称来源

### 新增：未读消息门禁 + Notifier 角色

- `claim next` 发现未读消息 → `UNREAD_MESSAGES <n>`，**exit 4**，不读消息不能领新任务（`--ignore-unread` 可强制）
- `msg inbox --json`、`msg show <id>`：供 Notifier 子 agent 消费
- 新增只读角色 `references/roles/notifier.md`：只允许 `inbox/show/list`，禁止 `send/ack/claim/git/写文件`
- `msg inbox --no-advance`：Notifier 读消息但不推进游标，失败不丢消息；游标只由 BA 自己推进
- `msg show <id>`：按 id 取单条完整消息（JSON），供摘要后追细节
- 对应 agent 定义：`com.anspire-open.agents/anspire-open-notifier.md`

## [1.6.1] - 2026-10-21

### 新增：可重跑的自测套件

- `skills/agent-workspace/tests/test_aw.py`，17 个用例，`python -m unittest discover -s skills/agent-workspace/tests -v`
- 覆盖：init 布局、verify 污染检测、claim 的 WIP=1 / 重启 / 并发、msg 寻址 / 游标 / ack / 离线队列 / bus 零文件、contract 四条 FAIL 规则、upgrade 检查
- 全部在临时目录运行，不改当前仓库

### 修复

- `git()` 超时现在转为 `GitError`，不再抛裸 `TimeoutExpired`
- `bus_flush` 现在把拉取/推送异常当作一次失败重试，离线时不会中断
- `_bus_fetch` 在读取路径上吞掉网络错误，读本地缓存

## [1.6.0] - 2026-10-21

### 新增：契约检查（跨 BA 接口对齐）

- `aw.py contract check [--strict] [--no-fetch] [--json]`
- 契约文件：`BA/contracts/<name>/vN.md` + `CURRENT`，已 ratified 的版本不可变
- 消费方在 `.feature/manifest.json` 里 `pin` 版本；缺失或落后都会失败
- 与消息通道联动：`contract-change` 后 consumer 未 `ack` → 超 deadline 失败，否则告警

检查规则：

| 规则 | 级别 |
|------|------|
| CURRENT 指向的版本文件不存在 | FAIL |
| feature pin < CURRENT | FAIL |
| feature pin > CURRENT | FAIL |
| consumer 未 pin | FAIL |
| 未声明 consumers | WARN |
| 契约变更未 ack | 超期 FAIL，否则 WARN |

文档：`references/global/contracts.md`；模板：`assets/templates/contract.md.tpl`。

## [1.5.0] - 2026-10-21

### 新增：BA 间消息（bus 分支）

统一走 git：**零文件的 `bus` 分支 + 空 commit**，commit message 即消息体。

- `aw.py msg send / inbox / list / ack / flush`
- 用 `git commit-tree` 造空 commit：**不 checkout、不碰工作区**，4 个 BA 并发安全
- 并发推送：被拒 → fetch → 基于最新 tip 重放 outbox → 重试（不 rebase、不 force）
- 离线可用：先落 `.aw/outbox/`，联网后自动重试
- 寻址：`agent_id` / `all` / `role:ba`；inbox 用本机游标只显示增量
- 契约回执：`msg ack <id> --ok|--reject`，生成 `contract-ack` 消息
- 输出标记 `→ me` / `→ me(cc)` / `→ <别人>`，避免误读

文档：`references/global/messaging.md`（格式、可见性、故障处理、规模估算）。
模板：`assets/templates/message.md.tpl`。

### 变更

- SKILL 硬约束新增：消息只走 bus，契约/决策才进 demand。
- 单条消息约 250B；4 BA × 20 条/天 ≈ 20KB/天，一年约 7MB。

## [1.4.0] - 2026-10-21

### 新增：升级检查（只读）

已运行项目升级到新版 skill 时，先看清要动什么。

- `aw.py upgrade [--json] [--idle-hours N]`：输出三段清单
  - **需要补**：BA/dispatch 的 4 个登记表、Deploy/README、feature 的 manifest
  - **需要清**：中间层 `workspaces/`、嵌套 worktree、已合并僵尸、失效登记、根分支污染、项目内 vendor 的旧 skill
  - **需要改**：根 `.gitignore` 的 `/*/`、各 worktree 的 `.local/`、旧文件名引用（`worktree-audit.md` 等）
- 附「不要动」护栏：不重建仓库、不 rebase、不改分支名。
- 僵尸 worktree 判定加入 `--idle-hours`（默认 1 小时），避免刚建的分支被误报。
- 新增 `references/lifecycle/upgrade.md`，含目录层面的「哪些要动 / 哪些不要动」对照表。

### 说明

1.x 内目录拓扑不变：升级是**补文件 + 改引用**，不是迁移。回滚只需删掉本次新增的文件。

## [1.3.0] - 2026-10-21

### 新增：任务认领（WIP=1）

同机多 BA 共享一个仓库时，解决"一个 BA 领了多个任务"。

- `aw.py claim whoami / next / take / release / list / doctor`
- `aw.py queue add / list / sync`（`sync` 从 `BA/demands/*/status.md` 扫"已就绪"）
- 身份：`AW_AGENT_ID`（稳定槽位）+ `AW_SESSION_ID` / `DSH_SESSION_ID`（本次启动）
- 互斥：`msvcrt.locking`（Windows）/ `fcntl.flock`（POSIX），进程退出自动释放
- 状态：`.aw/` 下**一个任务一个文件**，取代共享 Markdown 表的读-改-写竞态
- worktree 由认领创建（失败回滚），禁止手工 `git worktree add` 绕过
- 认领时把 `.feature/manifest.json` 提交到 feature 分支，记录"谁领的"
- `doctor --repair`：多领、死会话、缺 worktree 自动归档并退回队列

### 变更

- `req-registry.md` / `agent-registry.md` 降级为**只读快照**，认领真相在 `.aw/claims/`。
- SKILL 硬约束新增：认领是 worktree 唯一入口；一个 agent 只能持 1 个认领。
- `global/concurrency.md` 重写为"身份 + 锁 + WIP + doctor"，并补充共享工作区的 git 纪律
  （禁止 `git add -A`、commit 带 pathspec、index.lock 重试）。

## [1.2.1] - 2026-10-21

### 修复（Windows）

- **中文输出乱码**：启动时 `SetConsoleOutputCP(65001)` + stdout/stderr 统一 UTF-8。
  此前只设了 stdout，`cmd.exe`（cp936）下错误信息是乱码。
- **中文文件名迁移失败**：所有 git 调用加 `-c core.quotepath=false`。
  之前 `git ls-tree` 返回 `"\344\270\255..."` 形式的转义路径，导致"删不掉旧文件、搬不走进度"，
  迁移后根目录残留、`code/` 为空。
- **路径解析回归**：MSYS 返回的 `/c/...` 被 `pathlib` 判为非绝对路径，拼成 `C:\c\...`。
  现统一先做盘符映射再判断；顺手修了 `repo_root()` 对相对路径的回退。
- 子模块（gitlink）在迁移时用 `rmtree` 删除，不再抛 `IsADirectoryError`。
- `OSError` 统一转成可读提示（占用 / 不可写），不再甩 traceback。

### 新增（Windows 支持）

- `scripts/aw.cmd` 与 `scripts/aw.ps1` 启动器，自动在 `py` / `python` 之间选择。
- `references/global/platform-notes.md`：Windows（路径、长路径、跨盘符、文件占用、换行）、macOS、WSL。
- `verify` 在非 workspace 仓库给出明确提示（而不是刷一屏 FAIL）。

### 文档

- 补充「适用范围」：面向中大型项目、多需求并行、需要可追溯的交付；单文件脚本/一次性工具不适用。
- 明确本仓库（插件源码）自身不套用该规范，`aw.py verify` 在此报"不是 workspace 仓库"属预期。

### 已验证

- cmd.exe（cp936）下 audit/verify 中文正常。
- 含中文文件名的仓库迁移：跟踪文件进 `code/`，未跟踪文件保留，`verify` 全绿。
- 路径含空格 + 中文 + 非 ASCII 项目名的 init / verify / audit。
- 仓库在 D:、temp 在 C: 的跨盘符迁移。

## [1.2.0] - 2026-10-21

一次性交付原计划的 1.0.1（热修）+ 1.1.0（补全）+ 1.2.0（重构）。
**目录与分支模型未变**，已有 workspace 项目无需迁移。

### 修复（原 1.0.1）

- **破坏性命令**：把所有 `git checkout --orphan` 后的 `git rm -rf .` 改为 `git reset`。
  前者会连工作区文件一起删除（实测：目录只剩 `.git`）。
- **迁移流程跑不通**：原 Step 3→5 先建 `code/` 再 `git worktree add code develop`，必然报
  `fatal: 'code' already exists`；且会产生 `code/code/src` 双重嵌套。改为"先腾空根目录，再让 worktree add 把文件变进去"。
- 迁移文档中"根目录无 .gitignore"的错误表述。
- 重复粘贴的段落。
- 模板路径 `templates/` → `assets/templates/`。

### 变更（原 1.1.0 的规范清理）

- **单一写入者**：`status.md` 仅 BA 可写；QA 不 commit；Dev 只写 `.feature/`。删除 SKILL 中 QA 更新状态的步骤。
- **路径基准**：新增 `references/global/paths.md`，明确 `<repo-root>/BA/...` 才是跨 worktree 的正确写法。
- **新增 Explore 与 Release**：补上缺失的角色入口与 `develop → release → main` 发布/回滚流程。
- **多 BA 调优**：session ID 去掉 pid；stale 阈值 30 → 120 分钟；认领重试上限 3 次；活跃 BA > 3 启用号段。

### 新增

- `scripts/aw.py`：`init` / `migrate` / `verify` / `audit` / `next-req`。
- 校验脚本：11 项硬约束检查，可挂 CI / pre-commit，违规退出码 1。
- bootstrap 模板：`BA/dispatch/` 四个登记表、`Deploy/README`、各分支 `.gitignore`。
- `.feature/` 规范与模板：`manifest.json` / `status.md` / `traceability.md`。
- 根 README、LICENSE、CHANGELOG。

### 重构（原 1.2.0）

- `SKILL.md` 从 944 行拆为 138 行索引 + `references/{global,roles,init,lifecycle}`（15 篇）。
- Agent 定义从"复制规范"改为"指向规范"（薄壳），消除双份维护。
- 角色注入从"人肉截取 SKILL 段落"改为"给一个文件路径"。

### 迁移指南

- 1.0.x 项目：目录结构不变，但建议把 `status.md` 的写权限收归 BA，并在根目录跑一次 `aw.py verify`。
- 若曾在迁移中执行过 `git rm -rf .`，用 `git checkout <branch> -- .` 找回工作区文件。

## [1.0.0] - 2026-09

- 首个版本：workspace 根容器 + 平铺 worktree + 五角色工作流。
