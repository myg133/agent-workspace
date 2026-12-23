# 分支与 CI/CD 门禁

适用：workspace 模式的代码仓库；single 模式只要代码接远端 CI，也按本文件的门禁执行（“不接管 CI/CD”只表示 skill 不代跑流水线）。

本文件只定义**通用规则**。项目特有的分支前缀、必过 job、bridge 子流水线、环境分支、生成物、迁移工具和权限断言，写进项目画像 `BA/plan/ci-policy.md`（模板见 `assets/templates/ci-policy.md.tpl`），由 Planner 维护。项目画像与通用规则冲突时，以更严格者为准。

## 1. 写入权

| 动作 | 唯一执行者 | 其他角色 |
|------|-----------|---------|
| 需求/修复 worktree 内改代码、本地提交、跑相关测试 | Dev | BA 不实现；QA 不提交 |
| 代码分支 push、创建/合并 MR、删除远端代码分支 | **Planner** | BA / Dev / QA 禁止 |
| 取消流水线 | Planner，且只能取消**自己分支**上已被新提交取代的旧流水线 | 禁止取消 develop、release/test/main 或他人分支 |
| `demand` 分支状态、缺陷台账提交与 push | BA | Planner 不改 `status.md` |
| `plan/*.md`、`decisions/ADR-*` | Planner 写，按现有流程发布 | BA 只能读 |
| 验证与证据 | QA | 不改代码、不 commit / push / merge |
| 合并后 worktree 与本地分支回收 | BA | Planner 只删远端代码分支 |

例外：没有 active Planner（solo）时，BA 可代行代码远端操作，但必须在消息或台账里记录用户授权，并满足同样门禁；有 active Planner 后立即交回。

硬约束：

- 禁止直接 push 到 `develop`、`release`、`test`、`main`；所有合入走 MR/PR。
- 禁止对 `develop`、`release`、`test`、`main` 和共享集成分支使用 `--force`。
- BA 的 `demand` 分支 push 是文档状态提交，不属于代码分支远端写入。
- 凭据只从 `.aw/secrets/` 或环境变量读取，禁止回显、写日志、提交。
- Deploy 分支仍按 [deploy.md](../roles/deploy.md) 由 Deploy 角色推送；本文件的 Planner 独占只针对业务代码分支。

## 2. 分支模型

```text
develop
├── feature/<REQ>-<slug>            单需求功能
│   └── feature/<REQ>-line          仅多 BA 共同交付同一功能时汇总
├── fix/<BUG>-<slug>                普通缺陷
└── hotfix/<slug>                   仅真实热修
```

- `code/` 固定跟踪 `develop`；需求开发在 `worktrees/<REQ>` 或平铺 `feature-<REQ>/`。
- 一个需求一个 worktree、一个分支；WIP=1。
- 功能分支前缀按项目画像覆盖（例如 `feature/REQ-ONT-<slug>`）；未配置时用 `feature/REQ-xxx`。
- 集成分支 `feature/<REQ>-line` 只用于多个 BA 共同交付同一功能：
  - 子分支合入 line 只能由 Planner 操作；
  - line 推送触发 feature CI；CI 全绿后由 Planner 建一个 MR 到 `develop`；
  - 单需求可直接从 `feature/` 或 `fix/` 建 MR 到 `develop`，不强制经过 line。
- 普通缺陷用 `fix/*`；`hotfix/*` 只给确实要走热修发布流程的修复，且先确认发布槽与受保护变量可用。
- 常驻环境分支（如 `release`、`test`）与版本发布分支 `release/vX.Y.Z`（见 [release.md](release.md)）不是一回事；环境分支映射写项目画像，禁止混用。

## 3. 固定顺序

### 3.1 开工

1. `git fetch origin develop`。
2. 从最新 `origin/develop` 创建需求分支和 worktree；禁止基于过期本地 `develop`。
3. 记录基线 SHA，写入需求 `status.md` 或 `feature-meta/`。

### 3.2 推送前（Planner）

1. `git fetch origin develop`，检查 `develop` 是否前进；只记录前进，不因每次前进打断开发。
2. 将最新 `origin/develop` 合入当前分支，解决冲突。
3. 检查并处理三类易冲突产物：
   - 迁移编号；
   - 契约源文件及生成物；
   - 前端测试分片/清单（若项目有）。
4. 本地只跑与本次改动相关的测试；全量交给 CI。
5. 检查 diff、提交信息、测试结果后 push。
6. 创建 MR，目标 `develop`，标题 `<type>(<scope>): <subject>`。

### 3.3 合并前（Planner）

1. 再次 `git fetch origin develop`；若分支落后，回到“推送前”重新同步并推送，禁止合并过期分支。
2. 必须同时确认：
   - 父流水线全部 required job 成功；
   - 所有 bridge 子流水线成功；
   - `up-to-date-with-develop`（或项目等价门禁）成功；
   - 项目画像里的附加门禁（契约、生成物、分片检查等）成功。
3. 含 bridge 子流水线的 MR 禁止使用 `merge_when_pipeline_succeeds`；GitLab 可能在子流水线仍 pending 时提前合并。
4. 按当前 MR SHA 手动合并。
5. 合并后确认 `develop` 流水线成功，特别是构建和开发环境部署。
6. 通知 BA 更新需求/缺陷台账，确认 `develop` 提交号，通知 QA 做 Post-merge 复验。
7. `develop` 流水线失败时立即定位修复，禁止把红色 `develop` 留给其他人。

### 3.4 合并后清理

- BA 更新需求状态为 `已完成`，关闭相关缺陷，释放 claim，回收 worktree 和本地分支；
- Planner 删除已合并的远端代码分支（受保护分支除外）；
- 记录 `develop` 合并 SHA 与流水线结果，便于追溯。

## 4. CI 观察与重试

- 通过平台 API/CLI 查看状态；PAT 从 `.aw/secrets/` 或环境变量读取，禁止回显、写日志或提交。
- **流水线绿** = 父流水线成功 + 所有 bridge 子流水线成功；不能只看父流水线状态。
- 共享的 `develop` 流水线是抢占式的：
  - 禁止取消 `develop` 流水线；
  - 禁止取消其他人分支的流水线；
  - 只允许取消自己分支上已被新提交取代的旧流水线；
  - 同一分支避免堆积多条并行流水线，修改尽量合并后再推送。
- 失败必须拉取失败 job 的 trace 分类，不要盲目重试。
- 基础设施抖动（TLS 超时、git remote hung up、artifact upload timeout、偶发 ReadTimeout）可重试 1–2 次。
- 同一用例连续 2–3 次失败，视为确定性缺陷：修代码或修测试，停止碰运气重试。
- 禁止通过放宽/删除断言来制造绿色；修改断言前先确认产品行为与契约。

### 4.1 确定性失败分类

| 类别 | 处理 | 禁止 |
|------|------|------|
| 分支落后 | 合并最新 `origin/develop` 后重推 | 合并过期分支 |
| 生成物不一致 | 只改源文件/契约，再运行生成脚本，源与生成物一起提交 | 手改生成文件 |
| 迁移编号冲突 | 顺延编号并保持 `down_revision` 链连续；验证升降级往返；同步更新数量/头编号断言 | 改历史迁移或重复编号 |
| 最小授权/权限断言 | 新表登记正确归属角色，只给负责写入的角色授权 | 给其他角色加授权来变绿 |
| e2e 超时 | 先区分 CI 资源竞争与阈值过紧；阈值问题统一调整测试超时，不改产品行为 | 为过测试改变产品行为或禁用用例 |
| hotfix 变量缺失 | 普通缺陷改用 `fix/*`；确需热修时先确认受保护变量暴露 | 绕过保护或把普通修复塞进 hotfix |

项目画像补充具体 job 名、命令和文件路径。

## 5. 环境映射

默认模型（项目可用 `BA/plan/ci-policy.md` 覆盖）：

| 触发 | 默认动作 | 约束 |
|------|---------|------|
| `develop` 推送 | 运行 CI、构建镜像、部署开发环境 | 不修改发布 tag |
| UAT/`release` 分支 | 只把已有镜像 tag 切到 UAT，不重新构建 | 验证链只推进到 UAT |
| demo/`test` 分支 | 只切镜像 tag 到 demo，不重新构建 | 由用户手动推进，不自动发布 |
| `hotfix` 分支 | 运行 CI/构建，不发布开发环境 | 仅真实热修 |
| 版本发布/tag | 按 [release.md](release.md) 执行 | 生产发布需明确授权与回滚目标 |

环境分支名因项目而异，必须写进项目画像。验证默认只推进到 UAT；demo 与生产不自动发布。

## 6. 交付报告

### 6.1 BA → Planner

BA 交代码给 Planner 时必须给出：

- 分支名、worktree、HEAD SHA；
- 基线 `develop` SHA；
- 改动文件与测试结果（精确到命令/用例数）；
- 冲突处理说明（迁移号、契约、生成物/分片）；
- 阻塞项或未验证项；
- 明确说明“未 push”，由 Planner 推送。

### 6.2 Planner → 用户/下游

Planner 报告时必须给出：

- MR 编号与合并状态；
- 合并后的 `develop` SHA；
- 父/子流水线编号与结果；
- 开发环境部署结果或未完成原因；
- 台账更新与 worktree/claim 清理状态；
- 若使用了临时测试数据，说明是否已清理。

没有的项写“无”，不要省略或编造。

## 7. 硬禁止

- BA / Dev / QA 直接 push 代码分支或合并到受保护分支；
- 对受保护分支或共享集成分支 `--force`；
- 含 bridge 子流水线的 MR 使用自动合并；
- 取消 `develop` 或他人分支的流水线；
- 不看 trace 盲目重试、靠放宽断言制造绿色；
- 把 `.aw/`、绝对路径、凭据写入提交；
- 普通缺陷占用 `hotfix/*` 发布槽。
