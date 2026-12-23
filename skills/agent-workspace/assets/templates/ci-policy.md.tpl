# CI/CD 项目画像
`<项目名>`：Planner 维护 `BA/plan/ci-policy.md`，只写项目事实；通用 `references/lifecycle/ci-cd.md`。

## 1. 仓库与分支
`<remote>`；主干 `develop`；需求 `feature/REQ-<slug>`；可选集成 `feature/REQ-<line>-line`；普通 `fix/BUG-<id>-<slug>`；真实热修 `hotfix/<slug>`；保护 `develop/release/test/main`；常驻 `<release>`/`<test>` 非版本 `release/vX.Y.Z`。

## 2. 必过流水线
全绿：父 required `<job 列表>` + 所有 bridge `<触发条件/名称>` + 附加门禁。`<up-to-date-with-develop>` 未落后；`<contract/check:generated>` 源/生成物一致；`<web-shard-check>` 增删文件重生成；其他 `<...>`。

## 3. 环境映射
|触发|构建|部署/约束|
|---|---|---|
|`develop` push|`<是/否>`|`<开发环境>`，不改发布 tag|
|`<release>`|`<否，切已有 tag>`|`<UAT>`，验证止于 UAT|
|`<test>`|`<否，切已有 tag>`|`<demo>`，用户手动推进|
|`hotfix/*`|`<是>`|`<无>`，仅热修|
|版本 tag|`<按 release.md>`|`<生产>`，需授权/回滚目标|

## 4. 确定性失败处理
- `<up-to-date-with-develop>`：落后则合最新 `origin/develop` 再推，不合过期分支。
- `<contract / check:generated>`：改源/契约后跑生成脚本，不手改生成物。`<web-shard-check>`：重生成清单与源同提交，不手改用例数或只改一侧。
- 迁移撞号：顺延且链连续，校验往返，不改历史/重复号；最小授权失败：新表登记归属，仅授权写入角色。
- E2E 超时先分资源/阈值；统一调测试阈值，不改产品行为/禁用用例。保护变量缺失：普通缺陷 `fix/*`，真实热修补变量，不绕保护。

## 5. 生成物与迁移
契约 `<路径>` / `<命令>` / `<源+生成物>`；迁移 `<路径>` / 编号 `<规则>` / 长度 `<限制>`；分片 `<路径>` / `<命令>`。

## 6. 凭据与观察
`.aw/secrets/<name>.env` 或 `<NAME>`；查询 `<API/CLI 命令>`；只读、不回显 token、不写入日志/提交。

## 7. 报告附加字段
`<项目特有字段，例如部署环境编号、镜像 tag 规则、临时数据清理方式>`
