# 升级已运行的项目（1.x → 1.x）

保留 workspace 根/平铺 code/BA/Deploy/feature，禁重建/rebase/改分支名/批量改 worktree 名。只补缺文件、改引用；旧 BA/dispatch 表冻结快照，claim 才创建 .aw/；feature-meta 可补 manifest.json，旧 .feature 逐树 `git mv .feature feature-meta` 后提交。

清理仅：中间层移回根一级，嵌套 `git worktree repair` 或重建；已合并+干净+无未推送+闲置>1h 的僵尸 `git worktree remove` + `git branch -d`；失效登记 `git worktree prune`；根业务文件 `git rm -r --cached <path>` + `[Workspace] cleanup`；vendor 旧 skill 改外部安装+版本指针。

只补缺失，绝不覆盖真实数据。`<skill>/assets/templates/` 源 → 目标：
~~~text
ba-readme.md.tpl         BA/README.md
buglist.md.tpl           BA/bugs/buglist.md
dispatch-rules.md.tpl    BA/dispatch/rules.md
agent-registry.md.tpl    BA/dispatch/agent-registry.md
req-registry.md.tpl      BA/dispatch/req-registry.md
cleanup-log.md.tpl       BA/dispatch/cleanup-log.md
deploy-readme.md.tpl     Deploy/README.md
~~~
改 prompt 只引 SKILL.md、references/roles/<role>.md、aw.py，禁旧文件名/节号；`worktree-audit.md` → `references/lifecycle/audit.md`，`worktree-cleanup.md` → `references/lifecycle/cleanup.md`。各树 .gitignore 忽略 .local/；根保留 `/*/`。

预检只读：`python <skill>/scripts/aw.py upgrade`、`python <skill>/scripts/aw.py verify --strict`、`python <skill>/scripts/aw.py audit`。upgrade 输出需补/清/改及不动护栏，0 无事、1 待处理；每类处理后重跑。自定义 .tpl 只验存在；自建目录只查根污染；间接 prompt 引用人工查。

一项目/一树先跑完整需求；全量补文件改引用后重启会话。回滚 skill 切回版本指针；项目只删本次新增。`.aw/version.json`（不跟踪，`skill_version,upgraded_at`）；`BA/dispatch/upgrade-<ver>.md`（跟踪，时间/执行人/补项/遗留；如 upgrade-1.4.0.md）。
