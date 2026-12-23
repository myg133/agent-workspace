# Deploy — 部署配置（`deploy` 分支）

## 目录
`apps/<svc>/base/`：kustomization + deployment/service/ingress；`apps/<svc>/overlays/{uat,production}/`：tag/副本/env；`argocd/applications/` bootstrap 扫描，`argocd/bootstrap/` 排除；`environments/` 跨应用；`releases/` 快照；`scripts/` deploy/rollback/healthcheck。

## 纪律
只放部署配置，不放业务代码/不构建。生产只改 overlay tag、commit + push；不手动 `kubectl apply`，集群从 Git 重建。发布写 `releases/vX.Y.Z.yaml`；回滚提交旧 tag，不 `rollout undo`。
