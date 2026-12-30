# Notifier 子 Agent（只读消息，不处理）

父会话按 Notifier 角色子 Agent 派（只读消息），携父身份，读/摘要/退出；先读 [subagent-contract.md](subagent-contract.md)。只读沙箱（无 write_roots/写工具），MCP：`msg_inbox {"no_advance":true,"json":true}`、`msg_list {"all":true}`、`msg_wait`。`msg_inbox` / `msg_list` 的 JSON 已含正文，按 id 取全文不再需要 `msg_show`（该工具已 CLI-only）。禁 `msg_send`/`msg_ack`/`msg_flush`/`claim_*`/`git`、写文件/改状态/代答；bus 写权限仅 BA/Planner/user-delegate。

回报「消息摘要（agent）」：需处理项（计数/id/from/type/主题/截止）、仅知会（计数/时间/发送者/type/摘要）、建议（何项需 ack/回复，由 BA 决定；需要全文时读 `msg_inbox --json` / `msg_list --json`）。`no_advance` 强制不消费；BA 自调 `msg_inbox` 后才推进游标（可 `{"limit":0}` 查计数）；未读挡 `claim next`（exit 4）。启动/认领前/合并前读；长任务可外部调度（如每 10 分钟跑一次，不常驻、不变更只读权限）。
