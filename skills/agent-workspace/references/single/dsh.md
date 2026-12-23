# DSH 唤醒插件

共用 `agents/dsh/aw-wake/`；读取 `<local-root>/.aw/wake/<agent>.json` → DSH `agent.followup()`。复制到 DSH profile 的 plugins，安装后重启。
```powershell
$profile = "$env:USERPROFILE\.dsh\profiles\web"
New-Item -ItemType Directory "$profile\plugins" -Force
Copy-Item -Recurse agents\dsh\aw-wake "$profile\plugins\aw-wake"
dsh plugin --profile web add ./plugins/aw-wake
```
```bash
mkdir -p ~/.dsh/profiles/web/plugins
cp -r agents/dsh/aw-wake ~/.dsh/profiles/web/plugins/aw-wake
dsh plugin --profile web add ./plugins/aw-wake
```
`agents/dsh/aw-wake/cordis.patch.yml` 默认从 cwd 上行找 `.aw/`；不在根内就设 `config.repoRoot: D:/proj`（本地根、非 `app/`）或 `config.repoRoots: [D:/proj/a, D:/proj/b]`。无 `agentId` 则监听 `.aw/wake/*.json`（multi），有则单 agent；`agents` 可选白名单。不为多 BA 写死 `agentId`；一会话一 agent。

每 DSH 会话（桌面未继承 shell env 也一样）跑 `aw.py whoami`，插件不写 map。有 `DSH_SESSION_ID` 时写 `.aw/sessions/<agent>.map.json` 与 `.aw/sessions/by-session/<sha256(session)[:16]>.json`；map 键 `agent_id`, `session_id`, `session_source`, `session_authoritative`, `sessions`, `host`, `cwd`, `pid`, `updated_at`, `map_version`（2）。按 `session_id` 路由 live session，找不到 `map-offline`、不广播。插件只 wake，不回复/ack/改状态。
```bash
aw.py watch --ensure --interval 5
aw.py msg send --to ba-1 --type question --body "ping"
```
应写 `.aw/wake/ba-1.json`；`Get-Content .aw\aw-wake-debug.json -Tail 80` 查 `repo`（本地根）、`map`（按 agent）、`routes`（`resolve` 原因）、`agents`（活跃会话）；日志 `aw-wake: woke <session> for N message(s) of <agent>`。
