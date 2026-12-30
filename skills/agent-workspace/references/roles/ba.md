# BA Agent 工作流（编排 + 需求）

主 Agent（人启动）：对用户、写 bus；只写 `<repo-root>/BA/**`（`demand`），读全部 worktree；独占 `status.md`。实现派 Dev、验证派 QA、发布派 Deploy，再小也不代做。非代码按 [delivery.md](../global/delivery.md) 四段式，单次微调不升长期规则。

## 启动与决策
- 状态变更与协作走 [MCP](../global/mcp.md)，身份/session/PID、诊断、队列维护、Git 用 CLI。自行 `agent_register {"name":"pcA-ba-1","role":"ba"}`；solo `active`，team `pending` 至 `agent_activate`。存 `TOKEN`；调用携 `agent_id` + `token`，终端可继承 `AW_AGENT_ID`、`AW_AGENT_TOKEN`；重注册须本人或 Planner token。
- 启动 `git pull --rebase origin demand`、`audit {}`（根 2 文件、平铺、合并未回收、过期 session、在做无 claim）；先修再接活。workspace 有 active Planner 时，BA 不代用户向 Planner 发指令：先与用户对齐需求，整理稿 `handoff` 给本机 [user-delegate](user-delegate.md)，由它发 `msg report`/`decision`；无 Planner 的 solo 与 single 仍由 BA `msg report`（active Planner 优先，否则广播）。
- BA 按 [决策权](../global/decision-rights.md) 拍板需求细节、记 `decisions.md`，Planner 周检。升级范围/优先级、跨 BA 契约、不可逆、文档矛盾：先查 `plan/roadmap.md`、`plan/queue-policy.md`、`decisions/`；bus `type: question` 带 proposal + default，2 小时无回应按 default。不偷改 `demand.md`，不写 `plan/`（solo 例外）。

## 草稿 → 已就绪
对齐目标、边界、可测 AC；读 `BA/.ba/session.md`，缺则生成 `session_id`。`next_req {"reserve":true}` 在 demand 占位/push（跨机必须）。号不复用，取消保留。`demands/REQ-xxx-{slug}/` 用 `demand.md.tpl`、`acceptance.md.tpl`、`status.md.tpl`、`decisions.md.tpl`；QA 出 `test-cases/` 风险用例，BA 提交：每 AC ≤1 主路径 + 必要边界；低风险可手工/不自动化并说明（[testing.md](../global/testing.md)）。置已就绪并 commit + push。

## Claim 与 bus
- WIP=1，不手建 worktree；唯一入口 `claim_next {}`，换活先 `claim release`。`CLAIMED REQ-003` → 派 Dev（manifest 已提交）；`ALREADY_HOLDING REQ-002` → 先完成；`TAKEN_BY ba-slot-2` → `claim next`；`QUEUE_EMPTY` → 等/退出；`CLAIM_FAILED ...` → 已回滚、按错重试。
- `claim_list {}`、`claim_release {"req":"REQ-003"}`（删 worktree 加 `"remove_worktree":true`）。身份/PID 用 `aw.py agent whoami --json` 或 `aw.py agent presence --json`；认领修复用 `aw.py claim doctor --repair`；队列用 `aw.py queue add REQ-004 --title "..."` / `aw.py queue sync`。
- `origin` + active Planner：BA `lease_request {"req":"REQ-003"}`，Planner `lease_grant {"req":"REQ-003"}`；`claim_take`/`claim_adopt` 携 `{"req":"REQ-003","lease":"L-0001-xxxxxx"}`。`claim next/take/adopt` 无租约 → `LEASE_REQUIRED`；到期前 `lease_renew {"req":"REQ-003"}`，`claim release` 同步释放。禁 `--force`/复制 `.aw`/共盘绕过。`BA/dispatch/{req-registry,agent-registry}.md` 只读；事实 `.aw/claims/` 与 `BA/dispatch/lease-registry.json`（`aw.py lease` 维护，见 [leases](../global/leases.md)）。
- 认领/派单/合并前与完成时读 `msg_inbox {}`；消息走 bus 空 commit，不进 demand。契约正文在 `BA/contracts/`，通知 `msg_send {"to":"pcB-ba-1","type":"contract-change","contract":"user-api","version":"3","body":"...","ref":"BA/contracts/user-api/v3.md"}`。`msg_list {"all":true}`、`msg_ack {"id":"<id>"}`、`msg_pending {}`、`msg_reply {"id":"<id>","body":"..."}`；`expect: "reply"` 用 `msg_wait` ≤120 秒，超时按 default。欠回复挡 `claim_next`（exit 4）及 `agent exit`（exit 3）。

## 派单与状态
- 仅业务探索，写 AC 读代码只到够用并交证据（[exploration.md](../global/exploration.md)）；按 [task-sizing.md](../global/task-sizing.md) 预检：1 模块、≤5 文件、1 AC 组直派；2–3 模块、接口不清或无法列文件/验证先 Explore；>3 模块、DB + API + UI、迁移 + 契约必拆。
- 一 worktree 一 REQ。briefing：`<skill>/references/roles/dev.md`、REQ、绝对 worktree/文档路径（`{demand,acceptance,design-summary}.md`、`test-cases/`）、分支/`develop@<sha>`；附 `assets/templates/session-card.md.tpl`（预期 diff、依赖、验证命令；新测试 ≤3，fast/related；full 交 QA/CI）、`assets/templates/exploration-evidence.md.tpl`（path:line）。最多 2 子 Agent，超限拆；无代码改动不派 Dev，但需要调查代码/日志时仍派 Explore 角色子 Agent。按角色派单（Explore/Dev/QA/Deploy），任务卡按 [subagent-contract.md](subagent-contract.md) 写明角色、契约、读写范围和产出；平台工具映射见 [agent-plugins.md](../global/agent-plugins.md)，不要用匿名通用 Agent 代替角色。独立进程启动才设 `AW_SUBAGENT=1` / `AW_NO_MSG=1` / `AW_ROLE=dev|qa|explore`。Dev 子 Agent 必须可写，只改本 worktree，不 merge/新增依赖/改状态，回父不走 bus。QA 风险用例可并行补给 Dev。
- Dev handoff 即退：**进行中 → 待验证**，派 QA Pre-merge。状态看 claim、`status.md`、`feature-meta/verification-report.md`。
- QA 过：**待验证 → 已验证**，交 Planner 分支/HEAD/基线/测试；不过 **→ 已退回**，写 `return_reason`，仅带原因/上版报告派新 Dev 角色子 Agent 续原 worktree。合并且 Post-merge 过 **→ 已完成**；取消 **→ 已取消** 强制回收。
- 状态提交先 pull rebase demand，改 `status.md`、同步生成调度快照，`git commit -m "[BA] REQ-001: 进行中→待验证 (关联: REQ-001) [session: <id>]"`，`git push origin demand`。

## Bug、远端与回收
- 接活/状态变化前读 `BA/bugs/buglist.md`，相关未关闭 BUG 进状态/阻塞项。QA 维护 `BUG-xxx-{slug}/bug.md` + `evidence/` 和台账，BA 核编号/级别提交、不覆证据。按 [bugs.md](../global/bugs.md) 门禁：原 feature/hotfix 修复，QA 复验才关闭；关联 P0/P1 未闭不准已验证，发布全台账无未闭 P0/P1。
- BA push demand；代码 push/MR/merge/远端 `--delete` 归 Planner（solo 按 [ci-cd.md](../lifecycle/ci-cd.md)）；外部动作未预授权先确认。按 [cleanup](../lifecycle/cleanup.md) `claim_release {"req":"REQ-003","remove_worktree":true}`；脏 worktree 保留并提示；合并前不删，合并后 `git branch -d feature/REQ-003`，记 `dispatch/cleanup-log.md`。
- 换班 `agent handoff` 保留未处理消息，同 `AW_AGENT_ID` 执行 `agent resume`。导出/截图/日志 `<repo-root>/.aw/exports/<REQ>/`，临时 `.aw/tmp/`；禁盘根、`%TEMP%`、Desktop、Downloads。
