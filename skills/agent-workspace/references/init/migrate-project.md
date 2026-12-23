# 已有项目原地迁移

保历史/commit hash，不给业务分支新增提交；禁 `git filter-branch`、`git rebase -i`。`git status --porcelain --untracked-files=no` 必为空（先 commit/stash，禁止 --force 跳过）；`git worktree list` 只有主 worktree；先 `git clone --mirror . ../backup-$(date +%s).git`。

1. `MAIN=$(git rev-parse --abbrev-ref HEAD)`。`git ls-tree -r --name-only "$MAIN"` 和 `git ls-files --others --exclude-standard` 分别保存 `tracked.txt` / `untracked.txt`；临时清单优先放项目 `.aw/tmp/`（旧手工版 `/tmp/tracked.txt` / `/tmp/untracked.txt`）。单独查需保留的 ignored 文件（`.env`、`node_modules`、本机配置等不在 untracked 清单）。
2. `git checkout --orphan workspace` → `git reset`（只清 index，绝不用 `git rm -rf .`）；复制 `<skill-path>/assets/templates/root-gitignore.tpl` 和 `root-readme.md.tpl` 覆根文件、改占位，只提交 README.md/.gitignore（`[Workspace] 迁移：初始化根容器`）。
3. 用户本地文件先暂存 aside（迁移时用独立暂存，旧手工路径 `../aside`），核对恢复清单后再清根。仅按 tracked 清单删除旧业务文件，保 `README.md`、`.gitignore`、`.git`，清空目录；确认根无 `src/` 等业务目录。不要把代码直接 mv 进 `code/`；确认 `code/` 不存在再 `git worktree add code "$MAIN"`，把 aside 恢复到 `code/`，确认后清理 aside。
4. demand/deploy orphan、BA/Deploy worktree 和 bootstrap 按 [新项目 Step 3–5](new-project.md#step-35-bootstrap)。GitHub/GitLab Settings → Branches → Default branch 设 workspace；CI 显式 checkout 实际代码分支（develop 时用 `actions/checkout@v4` 的 `ref: develop`），通知协作者重新 clone。
5. 验 `git ls-files` 恰 README/.gitignore、`git worktree list` 根+code+BA+Deploy，业务文件仍在；`git -C code status --porcelain` 只有自己的未跟踪文件；`python <skill-path>/scripts/aw.py verify`。

回滚：从根逐个 `git worktree remove <code|BA|Deploy> --force`（先保护本地文件），`git checkout "$MAIN"`，`git branch -D workspace demand deploy`。原历史仍在；最终兜底 `../backup-*.git`。
