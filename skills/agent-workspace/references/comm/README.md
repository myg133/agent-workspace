# 通信层：Port 与 Adapter

角色只依赖 Port：`send(to, type, body, expect, ref) -> message_id`、`inbox(agent, session) -> messages`、`wait(agent, session, timeout) -> message`、`ack(agent, session, message_id)`。按 agent_id 寻址、authoritative session 投递、message_id 去重；子 Agent 默认 `can_receive=false`，权限由角色/会话契约决定。失败不得丢失，adapter 管本地 outbox、bus 兜底、MQTT 重试；claim/WIP=1、handoff 内容是 domain，msg report 选 Planner/广播是 BA 策略。

本地 inbox 管落盘/已读/ack；Git bus 审计与兜底；MQTT 实时/presence；MCP 对接 workspace 客户端；OMP/DSH 把唤醒转成会话轮次。见 [消息](../global/messaging.md)、[通道](../global/transport.md)、[watcher](../global/trigger.md)、[MCP](../global/mcp.md)、[插件](../global/agent-plugins.md)、[single MQTT + bus](../single/mqtt-bus-protocol.md)。
