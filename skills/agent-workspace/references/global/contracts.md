# 跨 BA 契约

`BA/contracts/INDEX.md` 人工索引契约→唯一 owner→consumers。每个契约目录有已批准不可变的 `vN.md`、唯一指针 `CURRENT`（一行 `vN`）。版本文件写 `owner`、`consumers`、`status`（`draft | review | ratified | deprecated`）、`breaking`、`since`、变更、接口（方法/路径/请求/响应）、兼容窗口。破坏性变更升大版本、并行支持迁移；不可直接改 ratified 文件（误改则回滚另开版本）。

每个 feature 在 `feature-meta/manifest.json` 写 `req`、`agent_id`、`"contracts":{"user-api":2}`；缺 pin 检查失败。owner 写 draft，发 `aw.py msg send --to pcB-ba-1,pcA-ba-2 --type contract-change --contract user-api --version 3 --deadline 2026-10-22T00:00:00Z --body "变更" --ref "BA/contracts/user-api/v3.md"`；消费方 `aw.py msg ack <id> --ok`，owner ratify + 更新 CURRENT 并提交，然后消费方更新 pin。正文在 demand，通知/ack 在 bus 空提交，pin 在 feature。

`aw.py contract check [--strict] [--no-fetch] [--json]`：0 通过 / 1 有问题。要限定本机 bus（不发网络请求）用 `--no-fetch`，跨机检查去掉。规则：R1 指针目标缺失、R2 pin 低于、R3 pin 高于、R4 consumer 所在 feature 未 pin → FAIL；R5 未声明 consumers → WARN；R6 未 ack → 过 deadline FAIL，未到 WARN。--strict 将 WARN 当失败。

BA 合并前 FAIL 不放行；develop MR CI 用 `--strict --no-fetch`（无本地 bus 时只查 pin）；日巡加 `aw.py claim doctor`。未启用（缺 BA/contracts/）可忽略；未 ack 查 `msg list --all` 或改人确认；漏 pin 则改 pin / release 前提醒。
