# 巡检（只读）

BA 启动在 `<repo-root>/BA` 执行 `git pull --rebase origin demand`、`python <skill-path>/scripts/aw.py audit`（配合 verify）。依次报卫生、拓扑、待回收、session；非零有待修。巡检发现问题、只修跟踪文件，删树/分支交 [cleanup](cleanup.md)。

- 根 `git rev-parse --abbrev-ref HEAD` 必 workspace，否则停业务恢复；`git ls-files` 只有 .gitignore/README.md（空则查提交，多业务文件则 `git rm -r --cached <path>` + `[Workspace] cleanup`）；`git add -A --dry-run` 无输出，否则查 `/*/`。
- `git worktree list`：根/workspace、code/develop、BA/demand、Deploy/deploy、feature-*/feature/REQ-*，一级平铺。中间层重建；code 分支错 `git -C code checkout develop`；目录在分支已删 `git worktree prune` 并清目录。
- feature 逐树查 `git status --porcelain`、`git log --oneline origin/develop..HEAD`；用 `git branch --show-current` 对照 `git branch --merged develop --format='%(refname:short)'`。已合并+干净+无未推送回收，脏标待处理，未合并跳过，取消走强制。
- `BA/dispatch/agent-registry.md` 查 online/stale；`git log --format=%ct --grep="\[session: <id>\]" -1` 找最后活动；默认 120 分钟无 commit 标 stale，接管须人工确认。
- 追加 `BA/dispatch/cleanup-log.md`：日期|对象（workspace-audit 或 REQ）|原因/结论（clean、merged-cleanup、cancelled）|处理|session。
