---
name: agent-workspace
description: 多 Agent（multi-agent）协作工作区规范（workspace / single 双模式；Git worktree、claim、handoff、WIP=1、MCP、bus、MQTT）。用于初始化/迁移 code/BA/Deploy 平铺 worktree，管理 develop/feature/REQ/release/hotfix 分支与 demand/deploy/bus 线，按 Planner/BA/Guide/Dev/QA/Deploy/Explore/Notifier 分工，执行 WIP=1 认领、队列、handoff/resume、状态/REQ 编号、缺陷台账、消息、wake、worktree 回收、发布/回滚。single 用于不改代码布局、独立 docs 仓库 + 本地 .aw 的双仓项目。用户提到多 Agent、多需求并行、worktree、认领、交接、分支污染、工作区迁移、发布/回滚时使用；普通单 Agent 自己编码（没有 BA/Planner 角色）、一次性脚本、纯 review 不适用。
metadata:
  short-description: 多 Agent 协作工作区（workspace/single）
  version: 2.12.0
---

# Agent Workspace

## 什么时候用

- 要把新项目或已有仓库搭成多 Agent 工作区；
- 要管多需求并行、WIP=1、claim、queue、handoff、worktree 回收；
- 要按 Planner/BA/Dev/QA/Deploy/Explore 分工；
- 要排查 worktree / 分支拓扑 / 认领 / 消息通道问题；
- 要做发布、回滚、部署配置；
- 已有传统仓库 + 独立 docs 仓库，想用 single 模式接入。

## 什么时候不用

- 普通单 Agent 自己编码（当前会话不是 BA/Planner、也没有 claim/worktree）、一次性脚本；
- 纯代码 review，不涉及角色、认领、worktree；
- 只需要普通 Git 分支，不需要多 Agent 协作层。

> 如果当前会话已经是 BA/Planner，或已有 claim/worktree，即使任务看起来像普通编码，也按本 skill 走；BA 不得因为“单文件/简单”自己实现。

一套 skill，两个模式：

| 模式 | 适用 | 运行时 |
|------|------|--------|
| **workspace** | 多仓库/多需求并行，`code/ BA/ Deploy/` 平铺 worktree，需要 demand/bus 分支 | `scripts/aw.py` → `aw_workspace.py` |
| **single** | 已有传统仓库 + 独立 docs 仓库，本地 `.aw/`，不想改代码仓库布局 | `scripts/aw.py` → `aw_single.py` |

**不要混用两种模式。** 先判断模式，再读对应文档和执行命令。

## 0. 先判断模式

按顺序：

1. 读当前目录向上最近的 `.aw/config.json`；
2. `profile: single` → **single**；
3. 存在 `code/ BA/ Deploy/` 布局，或 config 声明 workspace → **workspace**；
4. 两者都不匹配 → 不猜，运行 `onboard` 或问用户。

模式判断失败时不要自动 init，也不要把 workspace 的 demand/bus/deploy 规则套到 single 项目上。

## 1. 共享硬规则

1. **一个需求，一个容器**：一个 REQ 一个 worktree；合并/关闭即回收。
2. **一个事实，一个写者**：状态只有 BA 改；claim 只有本人持；契约只有 owner 批。
3. **WIP=1**：一个 agent 同时只持一个 REQ；先 claim，再交给对应角色执行。
4. **子 Agent 不接消息**：不接 inbox / 不 watch / 不 claim / 不写 bus；只读任务卡和 evidence，结果交回父 BA。
5. **探索权唯一**：BA 只做业务/文档探索；Explore/Dev 是代码探索 owner；fresh 子 Agent 默认零上下文。
6. **任务预检 + 开工自检**：BA 切片；子 Agent 只验 evidence/HEAD/入口/测试命令；第一次 compaction 就停。
7. **写入目录限定**：只写项目根/当前 worktree；临时 `.aw/tmp/`，导出 `.aw/exports/<REQ>/`；禁止盘根、`%TEMP%`、Desktop、Downloads、`..` 逃逸。
8. **BA 接用户任务先报备**：`msg report`；有 active Planner 发 Planner，否则广播。
9. **换班不换 agent_id**：handoff → 停进程；同一 `AW_AGENT_ID` 新会话 resume。
10. **代码默认无注释**：用命名/类型/测试表达意图；禁止 TODO/FIXME、注释掉的代码、给下一个 Agent 的提醒。
11. **新代码过原生 Lint**：JS/TS 用 ESLint，Python 用 Ruff，Go 用 golangci-lint；Rust 用 clippy/fmt，构建必须走 sccache + cargo-sweep；不放宽规则来通过。
12. **BA 不自己实现/测试/部署**：实现必须 spawn Dev，验证派 QA，发布派 Deploy；单文件、10 轮内完成都不是例外。
13. **缺陷台账**：QA 在 `BA/bugs/`（single 为 `<docs_root>/bugs/`）维护 `buglist.md` 与 `BUG-xxx/` 内容，BA 提交；未关闭 P0/P1 阻塞合并/发布。
14. **代码远端写操作归 Planner**：代码分支的 push、MR、合并与远端删除由 Planner 独占；BA/Dev/QA 只交本地提交、分支与 HEAD。CI 绿 = 父流水线 + 所有 bridge 子流水线通过；详见 [分支与 CI/CD 门禁](references/lifecycle/ci-cd.md)。
15. **跨机认领先拿租约**：团队模式（有 `origin` 且有 active Planner）下，BA 先 `lease request`，Planner `lease grant`，BA 再带 `--lease` 执行 `claim next/take/adopt`；本地 `.aw` 锁只保证同机互斥，不能代替租约；详见 [跨机认领租约](references/global/leases.md)。

共享细节：

- [开发规范：无注释 / 原生 Lint / 边界](references/global/dev-standards.md)
- [Lint Profiles：minimal / strict](references/global/lint-profiles.md)
- [非代码交付与协作纪律](references/global/delivery.md)
- [测试预算](references/global/testing.md)
- [缺陷台账](references/global/bugs.md)
- [分支与 CI/CD 门禁](references/lifecycle/ci-cd.md)
- [会话预算](references/global/session-budget.md)
- [探索权唯一](references/global/exploration.md)
- [任务预检](references/global/task-sizing.md)
- [换班 handoff](references/global/handoff.md)
- [写入边界](references/global/paths.md)（workspace 路径；single 用 [layout](references/single/layout.md)）
- [通信层 Port/Adapter](references/comm/README.md)
- [消息机制](references/global/messaging.md)、[通道](references/global/transport.md)
- [跨机认领租约](references/global/leases.md)
- [子 Agent 契约](references/roles/subagent-contract.md)

代码门禁：

~~~bash
python <skill>/scripts/aw.py lint comments --staged
python <skill>/scripts/aw.py hook install --pre-commit
python <skill>/scripts/aw.py hook status --pre-commit
~~~

workspace 钩子装在 workspace 仓库；single 钩子装在 `code_root` 的 git 仓库。

## 2. 角色

workspace 共 8 个角色：

| 类型 | 角色 |
|------|------|
| 主 Agent | Planner / BA / Guide |
| 子 Agent | Dev / QA / Deploy / Explore / Notifier |

single 使用其中 4 个：

~~~text
Planner（可选） / BA / Dev / QA
~~~

角色是权限契约，不是岗位名称。子 Agent 先读 [subagent-contract](references/roles/subagent-contract.md)，再读具体角色：

- [Planner](references/roles/planner.md)
- [BA](references/roles/ba.md)
- [Guide](references/roles/guide.md)
- [Dev](references/roles/dev.md)
- [QA](references/roles/qa.md)
- [Deploy](references/roles/deploy.md)
- [Explore](references/roles/explore.md)
- [Notifier](references/roles/notifier.md)

single 的角色差异见 [`references/single/roles/`](references/single/roles/ba.md)（只写差异，通用契约仍以 `references/roles/` 为准）；命令差异见 `references/single/`。

## 3. Workspace 模式

入口：`scripts/aw.py`；MCP：`scripts/aw_mcp.py`（仅 workspace）。

~~~bash
python <skill>/scripts/aw.py onboard
python <skill>/scripts/aw.py init my-project --name "My Project" --remote <url>
python <skill>/scripts/aw.py claim next
python <skill>/scripts/aw.py claim adopt REQ-001 --branch feature/REQ-001
python <skill>/scripts/aw.py lease request REQ-001
python <skill>/scripts/aw.py lease grant REQ-001
python <skill>/scripts/aw.py claim take REQ-001 --lease L-0001-xxxxxx
python <skill>/scripts/aw.py path check .aw/tmp/x.txt
python <skill>/scripts/aw.py msg report --subject "用户新任务" --body "..."
~~~

文档：

- [布局与分支](references/global/layout.md)
- [跨机认领租约](references/global/leases.md)
- [分支与 CI/CD 门禁](references/lifecycle/ci-cd.md)（项目特有 job/环境/生成物写 `BA/plan/ci-policy.md`）
- [路径基准](references/global/paths.md)
- [MCP](references/global/mcp.md)
- [唤醒插件](references/global/agent-plugins.md)
- [init / migrate](references/init/)
- [生命周期](references/lifecycle/)

## 4. Single 模式

统一入口：`scripts/aw.py`（自动路由到 `aw_single.py`）；**没有 MCP**。

~~~bash
python <skill>/scripts/aw.py init --root . \
  --code-root <code-root> --docs-root <docs-root> --base-branch develop
python <skill>/scripts/aw.py whoami
python <skill>/scripts/aw.py claim next
python <skill>/scripts/aw.py claim adopt REQ-001 --branch feature/REQ-001
python <skill>/scripts/aw.py path check .aw/tmp/x.txt
python <skill>/scripts/aw.py msg report --subject "用户新任务" --body "..."
~~~

文档：

- [single 布局](references/single/layout.md)
- [single 工作流](references/single/workflow.md)
- [setup](references/single/setup.md)
- [single profile](references/single/single-profile.md)
- [MQTT + bus](references/single/mqtt-bus-protocol.md)
- [OMP 唤醒](references/single/omp.md)
- [DSH 唤醒](references/single/dsh.md)

## 5. 读什么

| 你在 | 先读 |
|------|------|
| 不确定模式 | 本页 + `aw.py onboard` / 配置检查 |
| workspace BA / Planner | 角色文档 + `global/state-machine` + `global/concurrency` + `global/messaging` + `global/leases` |
| workspace Dev / QA / Explore | 对应角色 + `global/exploration` + `global/task-sizing` + `global/dev-standards` |
| 写方案/汇报/评审 | `global/delivery` |
| single BA / Planner | `references/single/workflow.md` + 角色 + 共享预算 |
| single Dev / QA | `references/single/workflow.md` + 角色 + 共享预算 |
| 推送 / MR / CI 门禁 | `references/lifecycle/ci-cd.md` + 项目 `BA/plan/ci-policy.md` |
| 发布/巡检 | `references/lifecycle/` |

## 6. 测试

~~~bash
python -m unittest discover -s tests -v
python -m unittest discover -s tests/single -v
~~~

测试按风险分层：fast / related / full；不要每次全量。

依赖：Python 3.8+、git 2.20+；只用标准库（single 的 paho 已 vendor）。
