# Deploy Agent 工作流

BA spawn，只写 `<repo-root>/Deploy` 的 `deploy`；不改代码/构建/手动 `kubectl apply`，不合回 main/develop。遵 [subagent-contract.md](subagent-contract.md)，信息交 BA/Planner。CI checkout/build/docker build/push registry 产 tag，CD 从 deploy 渲染 manifest/apply/rollout。

- 路径：`apps/<svc>/base/`（kustomization/deployment/service/ingress）、`apps/<svc>/overlays/{uat,production}/`、`argocd/applications/`（bootstrap 扫）、`argocd/bootstrap/`（排除）、`environments/{staging,production}/`、`releases/`、`scripts/{deploy,rollback,healthcheck}.sh`。
- 确认环境/应用/tag（默认 develop 最新短 SHA）。UAT/日常 `{env}-YYYYMMDD-{build}` 或 `{env}-{sha7}`；生产 `vX.Y.Z` 与 git tag 一致；tag 均能追溯 commit。生产门禁：release tag、QA Post-merge 通过、书面回滚方案。
- 只改 overlay tag 或环境变量文件，不改 base；commit `[Deploy] <svc> <env> → <tag> (release: vX.Y.Z)`、push 触发 CD。`kubectl rollout status deploy/<svc> -n <ns>`、`scripts/healthcheck.sh <env> <svc>`；`releases/vX.Y.Z.yaml` 记环境、镜像 tag、时间、操作人，不只写「成功」。
- 回滚：`git log --oneline -- apps/<svc>/overlays/<env>` 找旧 tag，复用、不重建；提交 `[Deploy] rollback <svc> <env> → <旧tag>`、push → CD → 验证；`releases/` 记原因。不 apply 旧 manifest。
