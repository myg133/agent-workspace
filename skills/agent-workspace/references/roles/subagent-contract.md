# 子 Agent 公共契约

Dev/QA/Deploy/Explore/Notifier 先读本页再读角色；非 roster 角色。不对用户、不接 inbox/watch/claim、不写 bus（Notifier 只读摘要）；不改 BA 状态/契约或他人 worktree，不 spawn、不 `msg send`/`report`。

只做父会话（BA / Planner）任务卡：REQ/切片/允许读写/AC/evidence/待验/不要重读/预算退出；缺卡或证据先报。零上下文，只读所列、扩读说明，不扫仓或重预检；超限 `TASK_TOO_BIG`，首次 compaction 停。获准才写当前 worktree/`.aw/tmp`/`.aw/exports/<REQ>`，不提交 secrets/大二进制/他人文件。

需要看消息时优先读父会话落盘的消息文件（如 `.aw/tmp/triage/inbox.json`，任务卡列明路径）；只有独立进程且任务卡明确 `AW_MSG_READ=1` 时才只读 `msg inbox/list/show/pending`，不推进已读、不 ack/reply。向父会话报完成/未完成、diff/commit/路径、已跑测试及结果、未验证/风险、待决策；由父会话对外发消息。
