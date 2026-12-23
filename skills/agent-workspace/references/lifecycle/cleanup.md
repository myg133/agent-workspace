# worktree 回收

一树一需求，结束即收。PR 合并+Post-merge 通过、巡检已合并残留 → BA 正常本地回收；取消 → BA 强制；用户要求按状态。远端删除归 Planner，solo 例外见 [CI/CD](ci-cd.md)；状态门禁见 [状态机](../global/state-machine.md)。

正常（根执行）：通知 Dev/QA；`git -C feature-REQ-001 status --porcelain` 和 `git -C feature-REQ-001 log --oneline origin/develop..HEAD` 均空，`git branch --merged develop | grep -F feature/REQ-001` 命中；`grep -q '已完成\|已取消' BA/demands/REQ-001-*/status.md` 确认终结（不能进行中/待验证；完成门禁见状态机）。任一失败标待处理，不自动删。`git worktree remove feature-REQ-001`、`git branch -d feature/REQ-001`（不能改 -D）；Planner `git push origin --delete feature/REQ-001`。

强制（取消/分支丢失）：须已取消，未提交有价值内容先导出 `BA/demands/REQ-xxx/archive/`，记原因。`git worktree remove feature-REQ-001 --force`、`git branch -D feature/REQ-001 2>/dev/null || true`；Planner `git push origin --delete feature/REQ-001 2>/dev/null || true`；`git worktree prune`。

`BA/dispatch/cleanup-log.md` 每项 `{日期} | {REQ} | {原因} | {方式} | {执行者}`，随下一 BA commit 提交。
