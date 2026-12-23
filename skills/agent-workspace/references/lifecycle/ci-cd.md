# 分支与 CI/CD 门禁

适用 workspace 代码仓库及有远端 CI 的 single（不代跑流水线）。Planner 在 `BA/plan/ci-policy.md` 记录项目分支前缀/环境/必过 job/bridge/生成物/迁移/权限断言（`assets/templates/ci-policy.md.tpl`）；冲突取严。

- Dev 只改需求/修复树、本地提交、跑相关测试；QA 验证与证据，不改代码/commit/push/merge。Planner 独占代码 push、开/合 MR、删远端代码分支；BA 管 demand 需求/缺陷状态提交与 push、本地树/分支回收；Planner 写 plan/*.md、decisions/ADR-*，不改 status.md。solo 无 active Planner 才可 BA 代行，记用户授权且同门禁，出现 active Planner 交回。Deploy 按 [角色](../roles/deploy.md) 推部署分支。
- develop/release/test/main 不直接 push，所有合入走 MR/PR；受保护分支与共享集成分支禁 --force。凭据只读 .aw/secrets/ 或环境，不回显/日志/提交；提交禁 .aw/、绝对路径、凭据。Planner 只取消自己分支被新提交取代的旧流水线，不取消 develop/release/test/main 与他人分支；合并改动再推，减少同分支并行。
- code/ 跟 develop；一 REQ 一分支/树（`worktrees/<REQ>` 或 `feature-<REQ>/`，WIP=1）。feature/<REQ>-<slug> 可按项目覆盖（未配用 feature/REQ-xxx）；仅多 BA 同交付时用 feature/<REQ>-line，由 Planner 合子分支、推 line 触发 feature CI、绿后单 MR 到 develop。单需求 feature/fix 可直接到 develop；普通缺陷 fix/<BUG>-<slug>，真实热修才 hotfix/<slug>（先核发布槽/受保护变量）。常驻 release/test 不同于版本 release/vX.Y.Z，见 [release.md](release.md)。

## 固定顺序

1. 开工 `git fetch origin develop`，从最新 origin/develop 建分支/树（禁过期本地），基线 SHA 写 status.md 或 feature-meta/。
2. Planner 推前再 fetch；develop 一般前进只记录不打断开发，推前合最新 origin/develop 解冲突。查迁移编号、契约源与生成物、前端分片/清单。跑相关测试，全量交 CI；核 diff/提交/测试，push 后开 MR→develop，标题 `<type>(<scope>): <subject>`。
3. 合前再 fetch，落后回上一步。父流水线全部 required jobs、全部 bridge 子流水线、`up-to-date-with-develop`（或等价）、项目附加门禁全过。含 bridge 禁 `merge_when_pipeline_succeeds`，按当前 MR SHA 手动合。
4. 核 develop 流水线尤其构建/开发部署，红立即修；通知 BA/QA 合并 SHA，QA Post-merge。BA 在 [状态机](../global/state-machine.md) 的完成门禁下更新台账、关闭缺陷、释放 claim、回收本地树/分支；Planner 删已合远端（非保护），记录合并 SHA+CI。

## CI 分诊与环境

平台 API/CLI 查父和全部 bridge；失败先取 job trace。TLS、remote hung up、artifact upload timeout、偶发 ReadTimeout 可试 1–2 次；同用例连续 2–3 次失败作确定性缺陷，不放宽/删断言造绿，先核产品/契约。
- 分支落后同步后重推；生成物改源重生并一起提交，禁手改；迁移顺延保持 down_revision、升降级往返、同步数量/头号断言，不改历史/重复编号。
- 权限失败登记正确归属，仅给写入角色授权；e2e 超时先分资源竞争/阈值，后者统一调测试超时，禁改行为/禁用；热修变量缺失先确认保护变量，普通缺陷用 fix，不绕保护。
- 默认 develop CI/建镜像/部署 dev（不改发布 tag）；release/UAT 切已有 tag 不重建（验证到此）；test/demo 切已有 tag 不重建且仅用户手推；hotfix CI/构建不部署 dev；生产按 [发布](release.md)，明确授权/回滚目标。环境名写项目画像，demo/生产不自动推。

## 报告

BA→Planner：分支/树/HEAD、基线 develop SHA、文件/测试命令与用例数、冲突处理（迁移/契约/生成物/分片）、阻塞/未验、明确未 push。Planner→用户/下游：MR 号/状态、develop SHA、父/子 CI 号与结果、dev 部署或未完原因、台账/树/claim 清理、临时测试数据是否清理。缺项写“无”，不省不编。
