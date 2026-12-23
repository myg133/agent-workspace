# {项目名称}

> {一句话说明项目做什么、给谁用}

## 目录 ↔ 分支对应表
| 路径 | 分支 | 用途 |
|---|---|---|
| `./` | `workspace` | 只跟踪 README.md + .gitignore |
| `code/` | `develop` | 开发主干、CI 构建 |
| `BA/` | `demand` | 需求、缺陷、迭代、Agent 注册 |
| `Deploy/` | `deploy` | Helm/K8s 配置，不构建 |
| `feature-REQ-xxx/`、`hotfix-xxx/` | `feature/REQ-xxx`、`hotfix/xxx` | Dev 按需隔离，合并后回收 |

## 快速上手
### 1. 克隆仓库
```bash
git clone <url> my-project
cd my-project
```
### 2. 注册主 worktree（如已部署过可跳过）
```bash
git worktree add code develop
git worktree add BA demand
git worktree add Deploy deploy
```
### 3. 接到需求后
用 `aw.py claim next`，勿手动执行等价的 `git worktree add feature-REQ-001 -b feature/REQ-001 develop`（从 `BA/` 用 `git worktree add ../feature-REQ-001 -b feature/REQ-001 develop`）。

### 4. 交付与 MR
Dev 在 feature 本地编码、测试、`git commit -m "[Dev] {描述} (关联: REQ-xxx)"`；不 push，交 BA 分支/HEAD/测试。Planner push/MR → `develop`（无 active Planner 按 `skills/agent-workspace/references/lifecycle/ci-cd.md`）；合并后 BA 按 `skills/agent-workspace/references/lifecycle/cleanup.md` 回收本地，Planner 删远端。

## 各角色 Agent 入口
先读 `skills/agent-workspace/SKILL.md` 和 `references/roles/<角色>.md`。BA 主 Agent 在 `BA/`。子 Agent：Dev/QA Pre-merge 在 feature；QA Post-merge 在 `code/` + staging；Deploy 在 `Deploy/`；Explore 任意目录只读。

## 硬规则
`git ls-files` 仅 README.md/.gitignore；不向 workspace 提 PR。双层 `.gitignore`：`*`/`!*/`/`!.gitignore`/`!README.md` 白名单、`/*/` 阻止 `git add .` 进入子目录；各 worktree 自管忽略规则。根下平铺，禁 `workspaces/`/`agents/` 中间层及 `feature-xxx/code/` 嵌套；BA 每次启动巡检。

## 详细文档
插件根（`plugin.json`）：`skills/agent-workspace/` 下 `SKILL.md`、`references/global/`、`references/roles/`、`references/init/`、`references/lifecycle/`、`assets/templates/`；`python skills/agent-workspace/scripts/aw.py verify`；`com.anspire-open.agents/` 角色定义、`BA/README.md` 等 worktree 指南。

## 平台运行目录
云运行目录通常为 `my-project/`（workspace 根）；`git worktree add` 用相对路径，无需适配。
