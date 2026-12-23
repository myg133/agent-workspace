# 路径基准与写入边界

跨 worktree 以 `<repo-root>/` 为基准（主 worktree 的 `git rev-parse --show-toplevel`）；相对路径默认只指本 worktree。脚本用 `ROOT="$(git rev-parse --path-format=absolute --git-common-dir | xargs dirname)"`；`BA="$ROOT/BA"`；`FEAT="$(git rev-parse --show-toplevel)"`；也可 `REQ_DIR="$(git rev-parse --path-format=absolute --git-common-dir)/../BA"`。例如从 feature 读 `<repo-root>/BA/demands/REQ-001/demand.md`（平铺时 `../BA/...` 也能读），不要写成 `BA/...`。

- BA 在 BA/，写 BA/**，可只读 code/；Dev 写自己的 feature，读 BA 对应需求；QA Pre-merge 读 feature、Post-merge 读 code 加需求，只报告；Deploy 在 Deploy/ 读部署+镜像清单，只写 Deploy/**；Explore 全部只读。兄弟目录可见≠可写，需改 BA 时交 BA。QA 产物由 BA 落盘，见[状态机](state-machine.md)。
- 写入只许项目根/当前 worktree 内授权位置。临时/缓存 `<repo-root>/.aw/tmp/`；导出/截图/日志 `.aw/exports/<REQ>/`（本地不提交）；入库证据 `BA/demands/<REQ>/evidence/` 仅 BA、Dev 放 `feature-meta/evidence/`。禁止盘根、C:/tmp、D:/tmp、/tmp、%TEMP%、%USERPROFILE%、Desktop、Downloads、~/tmp、`..` 逃逸；提交/消息/报告只用项目相对路径。
- 要求系统临时目录的工具先把 TMP/TEMP/TMPDIR 指向项目 .aw/tmp；改不了就在项目 cwd 运行，输出复制到 .aw/exports/<REQ>/，外部临时文件用后删除。
- 写前解析绝对路径检查允许根；`python <skill>/scripts/aw.py path check <path>`（workspace）/ `python <skill>/scripts/aw_single.py path check <path>`（single）：`ALLOWED <rel>` 才写，`DENIED` 即停，不要先写再挪。
