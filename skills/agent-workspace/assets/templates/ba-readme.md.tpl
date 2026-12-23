# BA — 需求管理（`demand` 分支）

## 目录
`demands/REQ-xxx-slug/` 需求/验收/状态/用例；`bugs/` 台账 `buglist.md` + `BUG-xxx-{slug}/`（QA 维护、BA 提交）；`backlog/inbox/` 原始、`backlog/refined/` 待排；`sprint/` 计划/回顾，`decisions/` ADR；`dispatch/` 下 `rules.md`、`agent-registry.md`、`req-registry.md`、`lease-registry.json`、`cleanup-log.md`；`.ba/` 会话、`.local/` 草稿不跟踪。其余随 demand 持久化。

## 提交纪律
```
git pull --rebase origin demand
git commit -m "[BA] {描述} [session: {session-id}]"
git push origin demand
```
## 启动检查
先 `git pull --rebase origin demand`，再 `python <skill-path>/scripts/aw.py audit`。
