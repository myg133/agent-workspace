# 缺陷台账（bug registry）

缺陷不是需求的子文件，而是跨 REQ 的持续记录。发现即登记，修复后由 QA 验证关闭。

## 1. 位置

| 模式 | 目录 | 提交者 |
|------|------|--------|
| workspace | `<repo-root>/BA/bugs/`（`demand` 分支） | BA |
| single | `<docs_root>/bugs/` | BA |

目录结构：

```text
bugs/
├── buglist.md
└── BUG-{三位数字}-{slug}/
    ├── bug.md
    └── evidence/
```

- `buglist.md` 是总览索引，只放一行摘要；
- 每个 bug 一个目录，`bug.md` 写复现、期望/实际、证据、修复与验证；
- 需求文档只引用 `BUG-xxx`，不要在 `demands/REQ-xxx/` 再复制一份 bug；
- 不新建 bug 专用 worktree；修 bug 复用 `feature/REQ-xxx` 或 `hotfix/xxx`。

## 2. 写入权

| 内容 | 维护者 | 提交者 |
|------|--------|--------|
| `buglist.md`、`BUG-xxx-*/bug.md`、`evidence/` | **QA** | **BA** |
| `status.md` 中的“未关闭 Bug”/阻塞项 | BA | BA |

- QA 负责登记、补充复现证据、建议级别/状态、验证后给出关闭结论；
- BA 负责落盘到 `demand` / docs 仓库并提交，提交信息带 `关联: BUG-xxx`；
- QA 不直接 commit / push / merge，不修改 `status.md`；
- `demand` 分支仍然只有 BA 的 session。

多 QA 并发时，编号冲突由 BA 在提交前统一校验；已使用的编号不复用。

## 3. 编号、级别与状态

| 字段 | 取值 |
|------|------|
| ID | `BUG-001` 起全局递增；目录名 `BUG-001-{slug}` |
| 级别 | `P0` 数据丢失/安全/瘫痪；`P1` 主流程或关键 AC 阻塞；`P2` 普通缺陷；`P3` 轻微问题 |
| 状态 | `open` / `triaged` / `fixing` / `verifying` / `closed` / `deferred` / `duplicate` / `wontfix` |
| 发现阶段 | `pre-merge` / `post-merge` / `production` |
| 来源 | `QA` / `CI` / `Dev` / `用户` / `生产` |

补充标记：

- `pre-existing`: 与本次 diff 无关的既有缺陷，仍登记但不计入当前 Dev 的返工；
- `escaped`: 合并后才发现（发现阶段为 post-merge / production）；
- `blocking`: 是否阻塞当前 REQ 合并或发布。

## 4. 流程

```text
1. QA 发现可复现问题 → 写 BUG-xxx/bug.md、证据、更新 buglist.md
2. BA 提交 QA 的 bug 内容；必要时与 Planner 确认优先级
3. 确认 P0/P1 时更新 REQ 的 status.md（阻塞/退回），并派 Dev
4. Dev 在原有 feature 或 hotfix 修复，加 1 条回归测试，commit 关联 BUG-xxx
5. QA 复验：通过 → 建议 status=closed；失败 → 退回 fixing 并补证据
6. BA 提交关闭记录；P2/P3 可标 deferred 延后
```

## 5. 门禁

- 当前 REQ 有关联的 `open` / `triaged` / `fixing` / `verifying` P0/P1：不能进入 `已验证`，不能合并；
- `release/vX.Y.Z` 发布前：`buglist.md` 中不能有未关闭的 P0/P1；
- P2/P3 可延期，但必须保留在 buglist，禁止口头消失；
- bug 修复按 [testing.md](testing.md) 加 1 条回归测试；测试审计仍保持原预算。

## 6. 模板

- 总览：`assets/templates/buglist.md.tpl`
- 单条：`assets/templates/bug.md.tpl`

QA 报告中的“问题（按严重度）”表要写对应 `BUG-xxx`；没有可复现问题则写“无”。
