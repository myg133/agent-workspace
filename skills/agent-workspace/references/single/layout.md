# 目录与路径

`<local-root>`（如 `D:/proj/`）非仓库；含独立 `app/`、`docs/`、`worktrees/`、不提交的 `.aw/`。不改代码布局，不建 `code/`、`BA/`、`Deploy/` 或 `feature-REQ-xxx/`；每 REQ 一 `worktrees/REQ-001/`（`.git` 指针、`src/`、`feature-meta/`），从 `base_branch` 建 `feature/REQ-xxx`，不嵌套 `app/`。

Docs：`demands/REQ-001/{demand.md,acceptance.md,status.md,test-cases/}` 仅 BA 写；`bugs/{buglist.md,BUG-001-{slug}/{bug.md,evidence/}}` QA 维护内容、BA 提交，Dev/QA 只读仓库。

## 写入边界
仅 `<local-root>` 或当前 worktree；临时/缓存 `<local-root>/.aw/tmp/`，导出/截图/日志 `<local-root>/.aw/exports/<REQ>/`，证据 `<docs_root>/demands/<REQ>/evidence/`（BA 写）。禁盘根 `C:/`、`D:/`、`C:/tmp`、`D:/tmp`、`%TEMP%`、`%USERPROFILE%`、Desktop、Downloads、`~/tmp` 和 `..` 逃逸；不提交/发送/报告本机绝对路径。

工具需外部临时目录：先设 `TMP`/`TEMP`/`TMPDIR` 为 `.aw/tmp`；不可改则项目内 cwd 执行，输出复制到 `.aw/exports/<REQ>/` 后删外部临时。写前解析绝对路径核前缀，`python <skill>/scripts/aw.py path check <path>`（两模式）：`ALLOWED <rel>` 才写，`DENIED` 停。
