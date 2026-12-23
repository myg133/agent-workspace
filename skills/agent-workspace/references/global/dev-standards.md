# 开发规范：注释、原生 Lint、边界

- 新增/修改默认不写解释注释，以命名/类型/测试/小函数表达；禁 TODO/FIXME/XXX、注释掉的代码、临时说明/交班留言，也不得藏进未使用变量、无用字符串或空 docstring。报错：`禁止用注释解释临时补丁或提醒下一个 Agent，请通过命名、类型或测试表达意图并直接修复根因。` 修根因，不能修则 issue/ADR；仅项目文档生成或契约要求的公开 API docstring 保留，只写契约。
- 必留：首行 shebang、Python 1/2 行编码声明、Go `//go:`/`//+build`/`//export`/`//line` 与 `import "C"` 前言、TS `/// <reference`、Rust `///`/`//!` 公开 API、`// SAFETY:`、法定 license/copyright。
- 存量默认仅列清单；用户要求才分模块。用原生词法/语法取字节区间逆序删，禁正则/整行替换/重排；逐文件同解析器复验（失败还原），逐批编译、最后原构建（失败撤最后批，勿手改逻辑）。JS/TS 用现有 TypeScript/Babel，不用 `removeComments: true`，JSX/TSX 连空外层 {} 删；Python `tokenize` 删 #、`ast` 处理独立字符串（留赋值/传参/返回字符串），`compile` 复验；Go `go/parser` → `ParseFile`；Rust `rustc`/`syn` 或按深度扫嵌套块。无标准词法器时说明并跳过。

原生 Lint：JS/TS ESLint 官方推荐+未用变量、Python Ruff、Go golangci-lint、Rust `cargo fmt --check` + `cargo clippy --all-targets -- -D warnings`，其他沿用项目官方 Lint。空项目/新后端只接一份配置；已有配置只在用户明确要求时加规则，不升级大版本/搬目录/放宽或删除规则。详见 [lint-profiles.md](lint-profiles.md)。

Rust：`unsafe`/`transmute` 限封装层，邻接 `// SAFETY:` 写不变量；可证明不变量才 `unwrap`/`expect`，否则 `Result`。构建必须 sccache（失败暴露日志，不静默退无缓存）+ cargo-sweep：`cargo install sccache --locked`、`cargo install cargo-sweep --locked`（按 CI 固定版本）；`RUSTC_WRAPPER=sccache`（PowerShell `$env:RUSTC_WRAPPER="sccache"` 或 Cargo `[build]` 的 `rustc-wrapper = "sccache"`），`SCCACHE_DIR="$HOME/.cache/sccache"`。CI 缓存此目录及所需 target，key 包 Rust 版本+Cargo.lock，禁凭据/生产配置。构建前/定期 `cargo sweep --time 7`（天数项目可改，不与 build 并行，不用 `cargo clean`），`cargo build --locked`、`cargo clippy --all-targets --locked -- -D warnings`、`sccache --show-stats`。

高危 API 默认仅三类：`eval`/`exec`/`new Function`、吞错（`except: pass`/空 catch/丢 err）、拖时间的 `sleep`/`time.Sleep`。例外仅现有底层封装，不搬业务代码绕过；存量仅列，未要求清零不改/不设失败。目录边界先数双向 import，原本互不引用才用原生 Lint import 规则禁止双向引用；不手写扫描器/搬代码，沿用目录名；新项目只设两个职责明确目录。

门禁：原生 lint+类型+原构建+相关测试（[testing.md](testing.md)，目标+related 过即停，不刷覆盖）。`aw.py lint comments [paths...]`（本次改动 `--staged`）；`aw.py hook install --pre-commit`、`aw.py hook status --pre-commit`（workspace 仓库 / single code_root Git 仓库）。项目 pre-commit 或工具 stop/subagentStop hook，缺后者由前者兜底；先跑通再装，只追加不覆盖，命中非零拒绝提交。
