# 首次接入

先判断模式，不直接 init。`aw.py onboard --json` 看 `initialized`、`mode=local|remote`（origin）、`team=solo|team`（Planner）、`identity`（AW_AGENT_ID）、`roster`（active/total/Planner）、`hook`（pre-push）、`questions`、`next`；只问缺失 questions。该命令仅 CLI，MCP 不再暴露。

- 空/仅 README → `aw.py init <dir> --name ...`（main/develop）；已有分支 → 先读 [迁移](migrate-project.md)，`aw.py migrate --main master` 或真实分支，不改名。非空不强 init。旧 feature 逐树 `git mv .feature feature-meta && git commit -m "[Dev] 迁移元数据目录"`。
- local 无 origin、bus 不跨机；remote 要 URL，立即 `--push` 外部可见须先确认。solo 不硬加 Planner，BA 注册即 active；team 第一 Planner bootstrap，BA pending 待激活。身份建议 `<机器>-<角色>-<序号>`；有身份才派单。
- solo 示例：`aw.py init my-project --name "My Project"` → cd my-project → `aw.py hook install` → `aw.py agent register pcA-ba-1 --role ba` → watch ensure → `aw.py doctor`。迁移后同装 hook/doctor；不装不校验手写 bus commit。
- team：`aw.py init my-project --name "My Project" --remote git@host:org/my-project.git --push` → 在 BA/ `aw.py agent bootstrap pcA-planner --role planner` → `aw.py agent publish`；各 BA `agent register <name> --role ba`（或 `agent_register`），Planner `agent_activate <name>`，再 publish。`--issue-token` 的 token 仅交该 agent。
- 首 agent `aw.py watch --ensure --interval 5 --wake-dir .aw/wake`，后续 `WATCH_RUNNING`。MCP 默认通知（`AW_MCP_NOTIFY=0` / `--no-notify` 关闭），宿主不转轮次时 `msg_inbox` / `msg_wait`。
- MQTT 默认不必配，无 mqtt.host 时 auto 只轮询 bus。跨机低延迟才 `aw.py transport status`、`aw.py transport set --mqtt-host 192.168.1.10 --mqtt-port 1883 --no-mqtt-tls`、`aw.py transport test`，重启 watcher 才订阅。密码 AW_MQTT_PASSWORD 非配置；MQTT 实时、bus 审计与断线补投。见 [transport.md](../global/transport.md)。
