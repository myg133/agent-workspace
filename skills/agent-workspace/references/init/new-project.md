# 新项目初始化

推荐幂等：`python <skill-path>/scripts/aw.py init my-project --name "My Project" --remote git@github.com:org/my-project.git`。创建根/分支/平铺 worktree、BA bootstrap/.local，按 --remote 配 origin 和本地 push.default，自检根恰两文件。`cd my-project && python <skill-path>/scripts/aw.py verify`。

## 手工（无 Python 环境）

1. `mkdir my-project && cd my-project` → `git init` → `git commit --allow-empty -m "[Init] workspace root"` → `git branch -m workspace`。从 `<skill-path>/assets/templates/` 复制 `root-readme.md.tpl`→README.md（改顶部占位）、`root-gitignore.tpl`→.gitignore；`git add README.md .gitignore` 并提交。
2. `git checkout --orphan main` 后 `git reset` 只清 index（永不 `git rm -rf .`）；写 README 占位后仅提交 README，再 `git checkout -b develop main`。

### Step 3–5 Bootstrap

3. 回 workspace，分别 `git checkout --orphan demand` / `git checkout --orphan deploy`，每次接 `git reset`，建 `demands backlog sprint decisions dispatch` / `apps environments releases scripts`，写 README 标题「需求管理」/「部署配置」并仅提交 README，再回 workspace。
4. 根运行 `git worktree add code develop`、`git worktree add BA demand`、`git worktree add Deploy deploy`；`git worktree list` 恰四项且一级平铺。迁移已有 code/ 时只做 demand/deploy 和 BA/Deploy。
5. 补下列 bootstrap；先建缺的父目录。

从同一模板目录复制，勿只建空目录：
~~~text
ba-readme.md.tpl         BA/README.md
agent-registry.md.tpl   BA/dispatch/agent-registry.md
req-registry.md.tpl     BA/dispatch/req-registry.md
dispatch-rules.md.tpl   BA/dispatch/rules.md
cleanup-log.md.tpl      BA/dispatch/cleanup-log.md
deploy-readme.md.tpl    Deploy/README.md
~~~
code/BA/Deploy 各建 `.local/{discussions,analysis,drafts,references}`，各自 .gitignore 缺 `.local/` 才追加；三个 worktree 分别提交。

`git remote add origin <url>` → `git push -u origin workspace main develop demand deploy`，设远程默认 workspace。验根 `git ls-files` 只有 README/.gitignore、`git add -A --dry-run` 无新增、四个 dispatch 文件存在、verify 全绿、五分支已推。后续 feature 建树见 [布局](../global/layout.md)。
