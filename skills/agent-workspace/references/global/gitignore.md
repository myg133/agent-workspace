# workspace 分支的 .gitignore（双层防御）

`assets/templates/root-gitignore.tpl` 的规则（顺序不变）：
```gitignore
*
!*/
!.gitignore
!README.md
/*/
```
只跟踪根 README/.gitignore；最后一行屏蔽所有一级 worktree，避免误加 mode 160000 gitlink。分支自管各 worktree 的 ignore；共享文档放 BA 或独立 orphan，不在根建 docs/。

修改后根目录验证：`git ls-files` 恰好 .gitignore、README.md；`git add -A --dry-run` 无新增；`git status --porcelain` 为空。`python skills/agent-workspace/scripts/aw.py verify` 内置三项。
