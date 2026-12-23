# BA Agent 注册表（只读快照）

以 `<repo-root>/.aw/claims/` 为准；`aw.py claim list` 生成。首次写入懒注册，各 commit 更新 `last_seen`；120 分钟无 commit 算 `stale`，接管须确认。追加行，不改历史；状态就地更新：`online` / `stale` / `offline` / `archived`。

| session_id | host | role | status | started_at | last_seen |
|---|---|---|---|---|---|
