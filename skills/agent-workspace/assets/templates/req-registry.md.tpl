# REQ 编号认领表（只读快照）

`aw.py claim next`、`.aw/claims/` 是认领入口和事实；本表留编号/人工备注。占号：`git pull --rebase` → 下一号 → 追加 → commit + push，被拒换号（≤3 次），编号永不复用。状态 `草稿` / `已就绪` / `进行中` / `已完成` / `cancelled`。

## 号段（活跃 BA > 3 时启用）
| BA | 号段 |
|---|---|

| REQ | 名称 | owner (session) | 认领时间 | 状态 |
|---|---|---|---|---|
