# 子 Agent 公共契约

子 Agent 按角色定义：`Explore` / `Dev` / `QA` / `Deploy` / `Notifier`；开工先读本页，再读对应角色契约 `references/roles/<role>.md`。不对用户、不接 inbox/watch/claim、不写 bus（Notifier 只读摘要）；不改 BA 状态/契约或他人 worktree，不 spawn、不 `msg send`/`report`。

| 角色 | 能力 | 写范围 | 工具要求 |
|---|---|---|---|
| Explore | 代码/链路/风险调查 | 只读 | 只读工具 |
| Dev | 实现、测试、本地提交 | 当前 REQ worktree | 必须可写 |
| QA | 验证、证据、缺陷建议 | 只读（可运行测试） | 只读工具 |
| Deploy | 环境/发布/回滚 | 仅 `Deploy/` | 可写（限 Deploy/） |
| Notifier | 消息摘要 | 只读 | 只读工具 |

父会话派单任务卡必须写明：`角色：<role>`、`角色契约：<skill>/references/roles/<role>.md`、允许读、允许写、输入文件/REQ/HEAD、产出/报告、预算/退出。平台只有通用子 Agent 时，角色名和角色契约仍写在任务卡第一行，通用类型只是执行载体：只读角色不得给写工具，Dev/Deploy 必须给写工具，不能用只读 Explore 代替 Dev。子会话按平台自动识别（OMP task 同进程不能传 env，按 `PI_SESSION_FILE` 形状识别）；独立进程才设 `AW_SUBAGENT=1`、`AW_NO_MSG=1`、`AW_ROLE=<role>`、`AW_SESSION_ID=<子会话 id>`。

只做父会话任务卡：REQ/切片/允许读写/AC/evidence/待验/不要重读/预算退出；缺卡或证据先报。零上下文，只读所列、扩读说明，不扫仓或重预检；超限 `TASK_TOO_BIG`，首次 compaction 停。获准才写当前 worktree/`.aw/tmp`/`.aw/exports/<REQ>`，不提交 secrets/大二进制/他人文件。

需要看消息时优先读父会话落盘的消息文件（如 `.aw/tmp/triage/inbox.json`，任务卡列明路径）；只有独立进程且任务卡明确 `AW_MSG_READ=1` 时才只读 `msg inbox/list/show/pending`，不推进已读、不 ack/reply。向父会话报完成/未完成、diff/commit/路径、已跑测试及结果、未验证/风险、待决策；由父会话对外发消息。
