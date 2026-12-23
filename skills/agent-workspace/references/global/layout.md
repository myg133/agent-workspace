# 目录、分支与命名

`<repo-root>/` 是主 worktree。一级平铺，禁中间层/嵌套；workspace 只跟踪 README.md/.gitignore（`git ls-files` 恰好两行），其余 worktree 各管自己的 ignore。

- 四个互无父的 orphan：`workspace`（根，BA 极少写）、`main`（无常驻 worktree，发布管理员/标记+tag）、`demand`（`BA/`，BA，需求/缺陷/迭代/调度）、`deploy`（`Deploy/`，Deploy/CD，Kustomize/Application/Ingress）。
- `develop` 出自 main，常驻 `code/`（代码/CI，只通过 PR 合入）；`feature/REQ-xxx` 出自 develop，`feature-REQ-xxx/` 由 Dev 开发；`release/vX.Y.Z` 出自 develop（临时、发布管理员、冻结回归）；`hotfix/{ticket}` 出自 main，`hotfix-{ticket}/` 由 Dev 修复。
- `REQ-{三位数字}`、目录 `REQ-xxx-{slug}`；提交 `[{区域}] {描述} (关联: {REQ}) [session: {id}]`，仅 demand 强制 session。Deploy 发布可写 `(release: v1.2.0)`。
- 根：`git worktree add feature-REQ-001 -b feature/REQ-001 develop`；BA 内把路径换 `../feature-REQ-001`。一 worktree 一需求，不复用；结束按 [回收](../lifecycle/cleanup.md)。
- `.local/{discussions,analysis,drafts,references}/` 是各 worktree 可选本地暂存，由自身 .gitignore 忽略；定稿复制到跟踪目录→git add→commit→删草稿，中间产物不必晋升。入 Git 用可见目录名：`feature-meta/`，不用 `.feature/`；旧项目每 worktree `git mv .feature feature-meta` 并提交；verify 仅 WARN，upgrade 列迁移项。
