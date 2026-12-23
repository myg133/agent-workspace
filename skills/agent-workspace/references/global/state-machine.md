# 需求状态机与写入权

`草稿 → 已评审 → 已就绪 → 进行中 → 待验证 → 已验证 → 已完成`。待验证可退回 `已退回 → 进行中`，`status.md` 必填 `return_reason`；草稿到待验证任意阶段可 `已取消`（BA 强制回收）。已验证≠已合并；已完成须合并 develop 且已回收 worktree。

- `已就绪 → 进行中`：demand.md/acceptance.md 非空、风险用例已生成（[testing](testing.md)），否则退已评审。
- `进行中 → 待验证`：Dev 自验通过且 `feature-meta/verification-report.md` 存在，否则留原状态。
- `待验证 → 已验证`（可开 MR/PR）：QA Pre-merge 通过、本 REQ 无未关闭 P0/P1；否则已退回。合并须已验证 + 未落后 develop + CI 父/全部 bridge 子流水线绿（[ci-cd.md](../lifecycle/ci-cd.md)）。上线/完成须 Post-merge e2e 过、worktree 回收、`buglist.md` 无未关闭 P0/P1（[bugs.md](bugs.md)）。

唯一写者：
- `BA/demands/REQ-xxx/{status.md,demand.md,acceptance.md,design-summary.md}`：BA（QA 可建议需求/AC，Dev 提供设计素材）；`test-cases/*.md` 和 `BA/bugs/{buglist.md,BUG-xxx-*/**}` 由 QA 产出、BA 提交；QA 不直接 commit，demand 历史仅 BA session。
- `feature-meta/{manifest.json,traceability.md,verification-report.md}`：Dev；QA 另产 `qa-report.md`。`BA/dispatch/agent-registry.md` BA 每次提交更新，`req-registry.md` BA 认领时写，`lease-registry.json` 仅用 `aw.py lease`（BA 申请/释放、Planner 签发）。`BA/plan/*.md` / `BA/decisions/ADR-*.md` Planner 写（相关 BA ack），其余只读。
- demand 状态变更：`git pull --rebase origin demand` → 改 status.md + dispatch/agent-registry.md 心跳 → `git add` 明确路径 → `git commit -m "[BA] REQ-xxx: 进行中→待验证 (关联: REQ-xxx) [session: <id>]"`（推荐旧→新）→ `git push origin demand`；失败 pull --rebase 后重试 ≤3 次。
