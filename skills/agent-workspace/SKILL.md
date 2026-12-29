---
name: agent-workspace
description: 多 Agent（multi-agent）协作工作区（workspace/single），用于初始化/迁移、并行需求、分支污染排查、Git worktree/回收、claim/WIP=1、queue、handoff/resume、REQ/状态与缺陷、发布/回滚、MCP/bus/MQTT/wake；按 Planner/BA/user-delegate/Guide/Dev/QA/Deploy/Explore/Notifier 分工。single 适合不改代码布局、独立 docs 仓库 + 本地 .aw。普通单 Agent 编码、一次性脚本、纯 review 不用；已有 BA/Planner 身份或 claim/worktree 时仍用。
metadata:
  short-description: 多 Agent 协作工作区（workspace/single）
  version: 2.15.2
---

# Agent Workspace

读最近一级 `.aw/config.json`：`profile: single` 优先（传统代码仓库 + 独立 docs 库 + 本地 .aw）；声明 workspace 或有平铺 `code/ BA/ Deploy/` 则 workspace。不明先 `aw.py onboard` 或询问，禁止猜测/自动 init；两种模式不能混用。统一入口 `scripts/aw.py` 路由到 `aw_workspace.py` 或 `aw_single.py`；只有 workspace 有 `scripts/aw_mcp.py`，single 不套用 workspace 的 demand/bus/deploy 规则。

## 共享硬规则

- 一个 REQ 一个 worktree，合并/关闭即回收；WIP=1，BA 本人先 claim 后派单，BA 独写状态，契约只由 owner 批。远端代码 push/MR/合并/删除归 Planner；BA/Dev/QA 交本地提交、分支及 HEAD。CI 绿必须含全部 bridge 子流水线。
- workspace 有 active Planner 时，用户意图只由本机 [user-delegate](references/roles/user-delegate.md) 向 Planner 发 `msg report` / `decision`；BA 先与用户讨论、把整理稿 handoff 给 delegate，不能代用户下指令（BA 的 report/decision 被工具拒绝）。solo（无 Planner）与 single 仍由 BA `msg report` 广播。团队跨机另需 BA `lease request` → Planner `lease grant` → BA `claim next/take/adopt --lease`，本机锁不能替代租约。
- BA 只做业务/文档探索和任务预检，不实现/测试/部署（哪怕单文件或十轮内），分别派 Dev/QA/Deploy；Planner 只做索引/派发/拍板。**子 Agent 优先**：Planner 的调查、BA 的较重调查（读多文件/调用链/CI 日志/消息正文；超过 1–2 条命令或 2KB 输出）以及按角色契约的实现/验证都用子 Agent，主会话只留结论和派发；单文件小改或 1–2 条便宜命令可自己做。OMP 直接用 `task` 工具：`tasks:[{agent:"scout",...}]` 只读调查、`agent:"task"` 实现/验证（没有 `spawn` 命令，不用手工设 env；子会话按 `PI_SESSION_FILE` 自动识别）；DSH/Codex/agy 用平台自带 subagent。fresh 子 Agent 只按任务卡校验 evidence/HEAD/入口/测试命令，首次 compaction 即停。子 Agent 不接 inbox、不 watch/claim/写 bus，结果交父会话。
- 仅写项目根/当前 worktree，临时 `.aw/tmp/`、导出 `.aw/exports/<REQ>/`；禁盘根、`%TEMP%`、Desktop、Downloads、`..` 逃逸。换班 handoff → 停旧进程 → 同 `AW_AGENT_ID` resume。
- 默认无实现注释、TODO/FIXME、注释掉的代码/交班留言；原生 Lint：ESLint/Ruff/golangci-lint/clippy+fmt；Rust 构建用 sccache + cargo-sweep；不得放宽规则。QA 维护台账（workspace `BA/bugs/`，single `<docs_root>/bugs/`），BA 提交；未关闭 P0/P1 阻塞合并/发布。
- 代码门禁：`python <skill>/scripts/aw.py lint comments --staged`；`aw.py hook install --pre-commit` / `aw.py hook status --pre-commit`，装在 workspace 仓库或 single 的 `code_root` Git 仓库。

## 读什么

- 角色：workspace 主 [Planner](references/roles/planner.md)、[BA](references/roles/ba.md)、[user-delegate](references/roles/user-delegate.md)、[Guide](references/roles/guide.md)；子先读 [子 Agent 契约](references/roles/subagent-contract.md)，再读 [Dev](references/roles/dev.md)、[QA](references/roles/qa.md)、[Deploy](references/roles/deploy.md)、[Explore](references/roles/explore.md)、[Notifier](references/roles/notifier.md)。single 仅 Planner（可选）/BA/Dev/QA，通用契约不变，[角色差异](references/single/roles/ba.md)和命令差异在 `references/single/`。
- workspace 首次接入读 [init / migrate](references/init/)（[onboarding](references/init/onboarding.md)）；日常 [布局与分支](references/global/layout.md)、[路径](references/global/paths.md)、[状态机](references/global/state-machine.md)、[并发](references/global/concurrency.md)、[跨机租约](references/global/leases.md)、[身份](references/global/identity.md)。命令：`aw.py init my-project --name "My Project" --remote <url>`、`aw.py claim next`、`aw.py claim adopt REQ-001 --branch feature/REQ-001`、`aw.py path check .aw/tmp/x.txt`。
- single：[布局](references/single/layout.md)、[工作流](references/single/workflow.md)（各角色均读）、[setup](references/single/setup.md)、[profile](references/single/single-profile.md)、[MQTT + bus](references/single/mqtt-bus-protocol.md)、[OMP](references/single/omp.md)、[DSH](references/single/dsh.md)。命令：`aw.py init --root . --code-root <code-root> --docs-root <docs-root> --base-branch develop`，再 `aw.py whoami`；同样支持 claim next/adopt、path check 和 `aw.py msg report --subject "用户新任务" --body "..."`。
- 通信：[Port/Adapter](references/comm/README.md)、[消息](references/global/messaging.md)、[通道](references/global/transport.md)、[MCP](references/global/mcp.md)、[watcher](references/global/trigger.md)、[唤醒插件](references/global/agent-plugins.md)。
- 执行：[探索权](references/global/exploration.md)、[任务预检](references/global/task-sizing.md)、[会话预算](references/global/session-budget.md)、[换班](references/global/handoff.md)、[开发规范](references/global/dev-standards.md)、[Lint profiles](references/global/lint-profiles.md)、[测试](references/global/testing.md)、[缺陷台账](references/global/bugs.md)；方案/汇报/评审读 [非代码交付](references/global/delivery.md)。
- 跨 BA：[契约](references/global/contracts.md)、[决策权](references/global/decision-rights.md)；运行环境：[平台差异](references/global/platform-notes.md)、[根 .gitignore](references/global/gitignore.md)。
- 推送/MR/合并：[CI/CD](references/lifecycle/ci-cd.md) + 项目 `BA/plan/ci-policy.md`；[生命周期](references/lifecycle/)：[发布](references/lifecycle/release.md)、[巡检](references/lifecycle/audit.md)、[回收](references/lifecycle/cleanup.md)、[升级](references/lifecycle/upgrade.md)。

依赖 Python 3.8+、git 2.20+、标准库（single vendor paho）；测试按 fast/related/full 风险分层，勿例行全量。全量入口：`python -m unittest discover -s tests -v`；single：`python -m unittest discover -s tests/single -v`。
