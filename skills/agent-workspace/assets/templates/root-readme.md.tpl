# {项目名称}

> {一句话说明项目做什么、给谁用}

本仓库采用 **Agent Workspace 工作流**（参见 `skills/agent-workspace/`），
使用 `workspace` 分支作为根容器，**所有 worktree 在仓库根平铺**（无中间目录层）。

## 目录 ↔ 分支对应表

| 路径 | 分支 | 角色 | 说明 |
|------|------|------|------|
| `./` | `workspace` | **根容器** | **只跟踪 README.md + .gitignore**（白名单防御） |
| `code/` | `develop` | CI 主工作区 | 主开发分支，CI 构建源；`.gitignore` 由 develop 跟踪 |
| `BA/` | `demand` | BA Agent | 需求管理、缺陷台账、迭代计划、Agent 注册；`.gitignore` 由 demand 跟踪 |
| `Deploy/` | `deploy` | Deploy Agent | helm/k8s/部署配置，不做构建；`.gitignore` 由 deploy 跟踪 |
| `feature-REQ-xxx/` | `feature/REQ-xxx` | Dev Agent | 需求开发，按需创建，合并后清理 |
| `hotfix-xxx/` | `hotfix/xxx` | Dev Agent | 紧急修复，按需创建 |

**所有 worktree 跟 `README.md` 同级**，在仓库根平铺，没有中间目录层（如 `workspaces/`）。

**关于 `.gitignore`**：
- 仓库根 `.gitignore` 使用**双层防御机制**：
  - **白名单层**：`!README.md` + `!.gitignore` + `*` + `!*/`
  - **`/*/` 屏蔽层**：忽略所有第一层子目录（worktree 都在第一层）
- 即使误操作 `git add .` 也不会污染 workspace 分支，worktree 完全不被影响
- 其他 worktree 各自的 `.gitignore`（如 `code/.gitignore`）由对应工作分支管理，workspace 一概不管

## 快速上手

### 1. 克隆仓库

```bash
git clone <url> my-project
cd my-project
# 默认在 workspace/ 主 worktree，看到这份 README
```

### 2. 注册主 worktree（如已部署过可跳过）

```bash
git worktree add code develop
git worktree add BA demand
git worktree add Deploy deploy
```

### 3. 接到需求后

在仓库根跑：

```bash
git worktree add feature-REQ-001 -b feature/REQ-001 develop
```

或在 `BA/` 里跑（用 `../` 回到仓库根，再平铺）：

```bash
cd BA
git worktree add ../feature-REQ-001 -b feature/REQ-001 develop
```

新 worktree 跟 `code/` `BA/` 在仓库根平铺，**没有中间目录层**。

### 4. 交付与 MR

在 `feature-REQ-xxx/` 里编码、测试、本地提交：

```bash
git commit -m "[Dev] {描述} (关联: REQ-xxx)"
# 不 push；把分支名 + HEAD SHA + 测试结果交 BA
```

BA 汇总后交 Planner，由 Planner push 并建 MR → `develop`（无 active Planner 时按 `skills/agent-workspace/references/lifecycle/ci-cd.md` 例外）。

MR 合并后由 BA 按 `skills/agent-workspace/references/lifecycle/cleanup.md` 回收本地 worktree；远端分支由 Planner 删除。

## 各角色 Agent 入口

- **BA Agent**（主 agent）→ 进入 `BA/` 目录
- **Dev Agent**（子 agent）→ 进入 `feature-REQ-xxx/` 目录
- **QA Agent**（子 agent）→ Pre-merge 进 `feature-REQ-xxx/`，Post-merge 进 `code/` + staging
- **Deploy Agent**（子 agent）→ 进入 `Deploy/` 目录
- **Explore Agent**（子 agent，只读）→ 任意目录

新 agent 启动时先读 `skills/agent-workspace/SKILL.md`（索引），再读 `references/roles/<角色>.md`。

## 硬规则

- ❌ `workspace` 分支**只跟踪 `README.md` + `.gitignore`**（`git ls-files` 必须只有这两个）
- ✅ `.gitignore` 使用**双层防御**：白名单层 + `/*/` 屏蔽所有第一层子目录
- ❌ 不向 `workspace` 分支提交 PR
- ❌ 不在仓库根加中间目录层（禁止 `workspaces/` `agents/` 等中间层放 worktree）
- ❌ 不做 worktree 二级嵌套（禁止 `feature-xxx/code/`）
- ✅ 各 worktree 自己的 `.gitignore` 由对应 agent 在对应工作分支维护（workspace 不管）
- ✅ BA Agent 每次启动时执行 workspace 巡检

## 详细文档

- 工作流规范：`skills/agent-workspace/SKILL.md`
- 全局约定：`skills/agent-workspace/references/global/`
- 角色工作流：`skills/agent-workspace/references/roles/`
- 初始化：`skills/agent-workspace/references/init/`
- 生命周期与发布：`skills/agent-workspace/references/lifecycle/`
- 模板：`skills/agent-workspace/assets/templates/`
- 自检工具：`python skills/agent-workspace/scripts/aw.py verify`
- 各角色 Agent 定义：`com.anspire-open.agents/`
- 各角色 README：见对应 worktree 根目录（如 `BA/README.md`）

> 以上路径均相对于本插件根目录（`plugin.json` 所在目录）。

## 平台运行目录

如果你在云开发平台（Claude.ai Projects、Cursor Cloud、Codespaces 等）使用本仓库：

- 平台的"运行目录"通常绑定到仓库根（`my-project/` = `workspace/` 主 worktree）
- 所有 worktree 都在仓库根平铺，**没有中间目录层、没有 worktree 嵌套**
- 平台无关：git worktree add 用相对路径 `xxx` 即可
- 不需要任何特殊适配