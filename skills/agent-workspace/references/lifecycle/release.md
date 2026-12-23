# 发布：develop → 生产

[CI/CD](ci-cd.md) 管代码 push/MR 门禁。版本分支 `release/vX.Y.Z` 不等于常驻 `release`/`test`（环境写 BA/plan/ci-policy.md）。main 仅经发布/热修合入，不直接提交；生产唯一依据是 main 发布 commit 上的 `vX.Y.Z` tag。

1. 目标 REQ 在 develop 全部已完成且 CI 绿；`git checkout -b release/v1.3.0 develop` 冻结，之后仅 bugfix。不兼容/大重构 MAJOR、兼容新功能 MINOR、修 bug/配置 PATCH；REQ 与版本无换算。改版本/CHANGELOG（用户可见变化）。
2. QA release 全量回归出 Post-merge；通过且 buglist.md 无未关闭 P0/P1 才 PR→main（squash/merge 按仓库）打 tag。tag 存在、QA Post-merge 过、明确授权与回滚目标才 Deploy 改 production overlay tag；健康/冒烟并观察 30 分钟。
3. release 修复 cherry-pick 回 develop，合 main 且回合后才删 release 分支；`Deploy/releases/vX.Y.Z.yaml` 记录 `version,date,commit,tag,images,verified_by,rollback_to`（commit 为 main 发布提交，images 为服务→带 tag 镜像）。
4. 回滚先确认坏 tag 与已知目标，Deploy 改 production overlay commit+push，等 CD rollout 并验证，main 写 revert tag 或记 releases/；勿仅 `kubectl rollout undo`（Git 必须可重建）。真实 `hotfix/xxx` 从 main 切，修根因合 main 后必回合 develop；普通缺陷用 `fix/*`。
