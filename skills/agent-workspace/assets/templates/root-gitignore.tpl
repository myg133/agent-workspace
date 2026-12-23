# 只跟踪根 README.md/.gitignore；/*/ 防 git add 进入平铺 worktree（.git 指向 .git/worktrees/<name>/）。
# workspace/demand/deploy 是独立 orphan 分支，各管各的 .gitignore。
*
!*/
!.gitignore
!README.md
/*/
