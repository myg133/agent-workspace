# agent-workspace

> 用 Git 当状态层的多 Agent 开发工作流：**一个需求 = 一个 worktree = 一个容器**。

[![Agent Plugins](https://img.shields.io/badge/spec-Agent%20Plugins%201.0.0-blue)](https://agent-plugins.org)
[![License](https://img.shields.io/badge/license-MITNC--1.0-green)](LICENSE)

## 它解决什么

单个 AI Agent 做长任务时，反复踩四个坑：

| 坑 | 这个工作流的解法 |
|----|------------------|
| 上下文被历史污染 | 每个需求一个 worktree + 一个子 Agent，用完即弃 |
| 目录越干越乱 | 仓库根只是容器，业务代码永远在 `code/` |
| 状态靠聊天记录 | 需求状态写进 `BA/demands/REQ-xxx/status.md`，随 Git 持久化 |
| 干了什么没人知道 | 提交信息带需求号与 session，`git log` 就是审计日志 |
| 跨机协作靠人喊 | 本地 inbox + `bus` 审计 + 可选 MQTT 实时；断线自动退回轮询 |
| Agent 为覆盖率写一堆测试 | 测试预算 + fast/related/full 分层；默认不跑全量，按风险测 |
| 多 Agent 只开会、不产出 | 会话轮数/上下文/子 Agent 预算 + 模型路由；无 diff 不 spawn |
| 常驻 BA 换班丢消息 | `agent handoff` / `agent resume` 复用 agent_id，保留 claim 和未处理消息 |
| BA 和子 Agent 重复探索 | 探索权唯一：BA 只做业务探索，Explore/Dev 是代码探索 owner；任务卡带 evidence |
| 子 Agent 跑太大、反复 compaction | BA 先做任务预检和切片；子 Agent 只做开工自检，第一次 compaction 就停 |
| 临时/导出文件乱写盘根 | 写目录限定：`.aw/tmp` / `.aw/exports/<REQ>`；禁止 `%TEMP%`、`C:/tmp`、`D:/tmp` |
| 子 Agent 收到父 BA 消息 | spawn 设 `AW_SUBAGENT=1` / `AW_NO_MSG=1`；extension 只投 authoritative session；`aw.py` 拒绝 `msg/watch/claim` |
| 用注释解释补丁、越写越多 | 默认无注释：命名/类型/测试表达意图；语言原生 Lint 兜底；存量分批清 |

## 适用范围

| 适合 | 不适合 |
|------|--------|
| 中大型项目、多需求并行 | 单文件脚本、一次性工具 |
| 多人 / 多 Agent 协作 | 个人短周期验证性开发 |
| 需要"需求 → 开发 → 验证 → 发布"可追溯 | 只求快速出原型 |

衡量标准只有一个：**维护 worktree 的成本 < 上下文隔离带来的收益**。

## 两种形态

| 形态 | 适用 | 入口 |
|------|------|------|
| **workspace** | 多需求并行、需要 `code/ BA/ Deploy/` 和 `demand/bus` 分支 | `scripts/aw.py` |
| **single** | 已有传统 `main/develop/feature/*` 仓库、文档在另一个仓库、单机/多机 | `scripts/aw.py` → `aw_single.py` |

single 模式不改造代码仓库，`.aw/` 放本地根，支持本地消息、bus v2、可选 MQTT；
现在与 workspace 模式一起放在本 skill 内；统一入口 `scripts/aw.py` 自动路由到 `aw_single.py`。
两种模式共享角色、claim、handoff、测试/会话预算和消息语义（本地 inbox / bus / MQTT / presence）。

> 本仓库是**插件源码**，自身不套用该规范（普通 `main` + PR）。所以在仓库根跑
> `aw.py verify` 会提示"不是 workspace 仓库"，属正常。

## 长什么样

```text
<repo-root>/              workspace 分支：只跟踪 README.md + .gitignore
├── code/                 develop   业务源码、CI 源
├── BA/                   demand    需求、迭代、调度表
├── Deploy/               deploy    部署配置（不做构建）
├── feature-REQ-001/      feature/REQ-001   按需创建，合并即回收
└── hotfix-xxx/           hotfix/xxx        按需创建，合并即回收
```

所有 worktree **平铺在仓库根下一层**，没有中间目录、没有嵌套。

## 30 秒跑起来

```bash
# 初始化一个空项目
python skills/agent-workspace/scripts/aw.py init my-project \
  --name "My Project" --remote git@github.com:you/my-project.git

cd my-project
python ../skills/agent-workspace/scripts/aw.py verify   # 自检
python ../skills/agent-workspace/scripts/aw.py audit    # 巡检
```

已有仓库请先读 [迁移指南](skills/agent-workspace/references/init/migrate-project.md) 的前置条件，再执行：

```bash
python skills/agent-workspace/scripts/aw.py migrate --main develop
```

## 角色

| 角色 | 层级 | 工作区 | 只做 | 规范 |
|------|------|--------|------|------|
| Planner | **主** | `BA/plan`、`BA/decisions` | 总规划、设计、跨 BA 协调（**不领任务、不改状态**） | [roles/planner.md](skills/agent-workspace/references/roles/planner.md) |
| BA | **主** | `BA/` | 需求、派单、状态（**唯一**写状态的人） | [roles/ba.md](skills/agent-workspace/references/roles/ba.md) |
| User Delegate | **主** | 只读（写 bus） | 本机用户代理：向 Planner 提需求/拍板，不认领、不执行 | [roles/user-delegate.md](skills/agent-workspace/references/roles/user-delegate.md) |
| Guide | **主** | 只读 | 向用户解释项目、进度、功能（**不改任何文件**） | [roles/guide.md](skills/agent-workspace/references/roles/guide.md) |
| Dev | 子 | `feature-REQ-xxx/` | 实现、测试、自验、PR | [roles/dev.md](skills/agent-workspace/references/roles/dev.md) |
| QA | 子 | feature / code | 验证、出报告（**不提交**） | [roles/qa.md](skills/agent-workspace/references/roles/qa.md) |
| Deploy | 子 | `Deploy/` | 部署配置、发布、回滚 | [roles/deploy.md](skills/agent-workspace/references/roles/deploy.md) |
| Explore | 子 | 任意（只读） | 摸底、调用链、风险 | [roles/explore.md](skills/agent-workspace/references/roles/explore.md) |
| Notifier | 子 | 只读 | 读消息、出摘要 | [roles/notifier.md](skills/agent-workspace/references/roles/notifier.md) |

> 只有 **Planner / BA / User Delegate / Guide** 是主 Agent，由人启动；其余必须由 BA spawn。团队模式下用户意图只由 User Delegate 向 Planner 发 `report` / `decision`。
> Guide 不进 team，不注册、不写 bus、不编辑文件。

## 工具

| 命令 | 作用 |
|------|------|
| `aw.py init <dir>` | 初始化 workspace 项目（幂等） |
| `aw.py migrate --main <branch>` | 原地迁移已有仓库（保历史、不改 hash） |
| `aw.py verify [--strict]` | 校验硬约束，可挂 CI / pre-commit |
| `aw.py audit` | 只读巡检：拓扑、僵尸 worktree、stale session |
| `aw.py next-req [--reserve]` | 计算编号；`--reserve` 在 demand 占位并 push |
| `aw.py queue add/list/sync` | 维护待认领队列 |
| `aw.py claim next` | 原子认领（**一个 agent 同时只能持 1 个**） |
| `aw.py claim adopt REQ` | 接管已存在的分支/worktree，保留未提交改动 |
| `aw.py lease request/grant/renew/release/list/show` | 跨机租约：团队模式先由 Planner 签发，再带 `--lease` 认领 |
| `aw.py path check <path>` | 写入前检查是否越出项目根 |
| `aw.py lint comments [paths]` | 注释门禁；`--staged` 只查暂存新增行 |
| `aw.py hook install --pre-commit` | 安装 pre-commit 注释检查 |
| `aw.py claim doctor` | 查一人多单 / 死会话 / 孤儿 worktree |
| `aw.py upgrade` | 旧项目升级检查：补什么、清什么、改什么（只读） |
| `aw.py msg` | BA 间消息：空 commit 走 `bus` 分支，带收件人与 ack |
| `aw.py contract check` | 契约一致性：pin 落后、consumer 未声明、变更未 ack |
| `aw.py doctor` | 一页巡检：workspace、拓扑、认领、队列、契约、模式 |
| `aw.py stats` | 运营指标（JSON / 表格） |
| `aw.py watch [--ensure] [--status] [--stop]` | bus 监听；`--ensure` 首个 agent 后台起，`--status` 查心跳 |
| `aw.py msg watch` | 单 agent 收件箱监听：有消息立即返回（`--once` exit 0/3） |
| `aw.py schema` | 机器可读工具清单（MCP + CLI），避免读源码 |
| `aw.py hook install` | pre-push 校验 bus 消息格式 |
| `aw.py msg doctor` | 扫描 bus 历史的消息质量问题 |
| `aw.py agent bind/roster/exit` | 终端绑定身份、维护名册、退出会话 |
| `aw_mcp.py` | stdio MCP 适配层：每个 agent 一个进程，工具即 CLI |

依赖 Python 3.8+ / git 2.20+，只用标准库。

Windows 直接用 `aw.cmd verify` 或 `.\aw.ps1 verify`（自动选择 `py` / `python`）；
Linux / macOS 用 `./scripts/aw verify`。中文输出、盘符、长路径等细节见
[platform-notes.md](skills/agent-workspace/references/global/platform-notes.md)。

## 配套：bus 消息可视化

bus 上的消息是空 commit，直接 `git log` 很难读。配套仓库：

**[agent-workspace-bus-viewer](https://github.com/myg133/agent-workspace-bus-viewer)**

- 只读 bus，不写任何 ref，不替代 `aw.py msg`；
- 生成自包含 HTML，或起本地服务实时刷新；
- 支持按 thread 聚合、全量视角、跨代（`--all-generations`）；
- 对齐消息格式 v2（`expect` / `reply_by` / `re` / `result`）。

```bash
git clone https://github.com/myg133/agent-workspace-bus-viewer
cd agent-workspace-bus-viewer

# 有本地 clone
bun run bus-report.ts serve --repo /path/to/your-workspace --out ./out --port 8787

# 没有 clone：只拉 bus 分支，不检出工作区
bun run bus-report.ts serve --remote git@github.com:you/your-repo.git --out ./out --port 8787
```

打开 <http://127.0.0.1:8787>。Bun / Deno / Node 任一即可。

> 这是独立仓库，不属于本 skill；本仓库只负责写 bus，它负责读 bus。

## 唤醒插件（omp / pi / DSH / Codex / Antigravity CLI）

watcher 只写 `.aw/wake/<agent>.json`；“有新消息 → 模型起一轮”需要客户端插件：

| 客户端 | 插件 | 机制 |
|--------|------|------|
| omp / pi | `skills/agent-workspace/agents/omp/aw-wake.ts` | 统一插件：MCP notification + wake 文件，按消息 id 去重 |
| DSH | `agents/dsh/aw-wake/` | 轮询 wake 文件，调用 `agent.followup()` |
| [Codex 启动与排障](skills/agent-workspace/references/global/agent-plugins.md#4-codex) | [aw_wake.py](skills/agent-workspace/agents/codex/aw_wake.py) | 独立监听 wake 文件，通过 `codex queue --thread … --resume` 定向唤醒 |
| [Antigravity CLI (agy)](skills/agent-workspace/references/global/agent-plugins.md#5-antigravity-cli-agy) | [agents/agy/aw-wake/](skills/agent-workspace/agents/agy/aw-wake/) | 原生插件：`SessionStart`/`PreToolUse`/`Stop` hooks + 后台 `wait_wake.py` 唤醒 + `aw-agy` 隔离启动器 |

安装、环境变量与自证日志见
[agent-plugins.md](skills/agent-workspace/references/global/agent-plugins.md)。

## 自测

```bash
python -m unittest discover -s skills/agent-workspace/tests -v
python -m unittest discover -s skills/agent-workspace/tests/single -v
```

当前用例覆盖：布局、巡检、认领并发、消息寻址/游标/回执/离线队列/阻塞等待/低延迟监听、反馈义务与欠回复门禁、契约检查、升级检查、身份/会话绑定与映射、令牌、MCP 握手与通知、唤醒插件。
全部在临时目录运行，不碰当前仓库。

## 升级已有项目

```bash
aw.py upgrade      # 只读：列出「需要补 / 需要清 / 需要改」
```

目录拓扑在 1.x 内不变，升级只做**补文件**和**改引用**，不重建、不 rebase、不改分支名。
详见 [upgrade.md](skills/agent-workspace/references/lifecycle/upgrade.md)。

## 多个 BA 同机协作

4 个以上 BA 共享一个仓库时，给每个会话注入稳定槽位：

```powershell
$env:AW_AGENT_ID = 'ba-slot-1'; omp
```

### 会话↔agent 映射 v3

`.aw/sessions/<agent>.map.json` 是「会话↔agent」的唯一权威映射；
`.aw/sessions/by-session/<sha256(session_id)[:16]>.json` 是反向映射，供会话从自身 session id 反查 agent id。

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

- 只在真实会话来源下写；`generated` / `mcp` 只代表“某个进程用过这个身份”，不得用于会话定位；
- `sessions` 保留最近 8 条；120 分钟内出现不同 `session_id` 时追加并 warn；
- `agent whoami --session <SID>` 可用反向映射解析，`--json` 的 `resolved_by` 为 `session-map`；
- 映射是本机文件，不跨机同步。

认领走工具，不走表格：

```bash
aw.py claim next      # CLAIMED REQ-003 / ALREADY_HOLDING REQ-002 / QUEUE_EMPTY
aw.py claim list
aw.py claim doctor --repair
```

团队模式（有 `origin` + active Planner）跨机认领先走租约：

```bash
aw.py lease request REQ-003       # BA
aw.py lease grant REQ-003         # Planner
aw.py claim take REQ-003 --lease L-0001-xxxxxx
```

本机 WIP=1 由锁 + 每任务一文件强制，**重启也不会多领**（判定用 agent_id 而非 session）；
跨机互斥由 demand 上的租约保证。详见
[concurrency.md](skills/agent-workspace/references/global/concurrency.md) 与
[leases.md](skills/agent-workspace/references/global/leases.md)。

## 仓库结构

```text
plugin.json                          Agent Plugins 清单
com.anspire-open.agents/             六个角色的 agent 定义（薄壳，指向规范）
skills/agent-workspace/
├── SKILL.md                         入口索引（138 行）
├── references/
│   ├── global/                      布局、路径、.gitignore、状态机、并发
│   ├── roles/                       六个角色的完整工作流
│   ├── init/                        新建 / 迁移
│   └── lifecycle/                   巡检 / 回收 / 发布
├── assets/templates/                19 个模板
└── scripts/aw.py                    CLI
docs/                                设计稿与案例（含归档）
```

## 安装

**作为 Agent Plugins 插件**：把本仓库放到客户端的插件目录（含 `plugin.json` 即被识别）。

**作为 Agent Skill**：把 `skills/agent-workspace/` 复制到 `~/.claude/skills/` 或项目的 `.agents/skills/`。

**什么都不装**：直接读 [SKILL.md](skills/agent-workspace/SKILL.md)，手工执行里面的命令。

## 设计取舍

- **仓库根是空容器**：`git clone` 后几乎看不到代码，要用 `code/` 进工作区。代价换来的是"平台锁死运行目录"也不影响并行开发。
- **状态只在 Git 里**：不引入数据库/服务端，任何 Agent 崩溃后 `git pull` 即可恢复现场。
- **规范必须有脚本兜底**：文档只能"告诉"，`aw.py verify` 才能"证明"。两者缺一不可。

## License

[MIT + NO CLAUDE License (MITNC-1.0)](LICENSE)
