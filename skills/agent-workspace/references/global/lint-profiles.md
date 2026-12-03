# Lint Profiles（最小 / 严格）

> 规则归语言生态，不归 aw.py。
> 本文件只规定：用哪个工具、哪套基线、什么命令、哪些例外。
> 项目只保留一份配置；skill 不复制规则。

## 0. 两档

| 档位 | 目标 | 适合 |
|------|------|------|
| **minimal** | 官方默认 + 编译/类型 + 必要安全规则，低噪音 | 新项目、老项目接入、日常提交 |
| **strict** | minimal + 安全、异步、边界、panic 类规则 | 核心服务、发布门禁、存量已清理的项目 |

不要一开始就 strict。先 minimal 跑通，再按痛点加规则。

## 1. JS / TS

工具：ESLint + Prettier。minimal：

~~~js
// eslint.config.js
import js from "@eslint/js";
import tseslint from "typescript-eslint";

export default tseslint.config(
  js.configs.recommended,
  ...tseslint.configs.recommended,
  {
    rules: {
      "no-eval": "error",
      "no-new-func": "error"
    }
  }
);
~~~

strict 追加：`recommendedTypeChecked`、`no-floating-promises`、`no-misused-promises`、`consistent-type-imports`；目录边界用 `no-restricted-imports`。

~~~bash
npx eslint .
npx prettier --check .
~~~

## 2. Python

工具：Ruff + 类型检查（mypy 或 pyright）。minimal：

~~~toml
# pyproject.toml
[tool.ruff]
line-length = 100
target-version = "py310"

[tool.ruff.lint]
select = ["E4", "E7", "E9", "F"]
~~~

strict 追加：

~~~toml
[tool.ruff.lint]
select = ["E", "F", "I", "B", "UP", "S", "SIM", "RUF"]
~~~

- `S` 是 bandit 安全规则（eval、吞错等）；
- 目录边界用 `import-linter`，不要手写扫描器；
- 公开 API docstring 是否保留由项目定，不与注释门禁混在一起；
- 测试目录可对 `S101` 等做 per-file ignore，不要全局关 `S`。

~~~bash
ruff check .
ruff format --check .
mypy .            # 或 pyright
~~~

## 3. Go

工具：gofmt + go vet + golangci-lint。minimal：

~~~yaml
# .golangci.yml（示意，按当前版本 schema 调整）
linters:
  enable:
    - errcheck
    - govet
    - ineffassign
    - staticcheck
    - unused
~~~

strict 追加：`gosec`、`bodyclose`、`errorlint`、`revive`、`gocritic`、`depguard`。

~~~bash
gofmt -l .
go vet ./...
golangci-lint run
~~~

## 4. Rust

工具：rustfmt + clippy + sccache + cargo-sweep。minimal：

~~~bash
# Windows: $env:RUSTC_WRAPPER="sccache"
export RUSTC_WRAPPER=sccache
export SCCACHE_DIR="$HOME/.cache/sccache"

cargo sweep --time 7
cargo fmt --check
cargo build --locked
cargo clippy --all-targets --locked -- -D warnings
sccache --show-stats
~~~

strict 追加：

~~~bash
cargo clippy --all-targets --locked -- -D warnings -W clippy::undocumented_unsafe_blocks -W clippy::unwrap_used -W clippy::expect_used
~~~

- 构建必须走 sccache，CI 缓存 `SCCACHE_DIR` + `target`；
- `cargo sweep --time 7` 在构建前或定时清理，不能和构建并行；
- 不用 `cargo clean` 代替 sweep；
- `///` / `//!` 只写公开 API 契约；
- `unsafe` / `transmute` 限定在封装层，必须有 `// SAFETY:`；
- `unwrap` / `expect` 只在能证明不变量时使用；
- 测试代码可在模块级 `#![allow(clippy::unwrap_used)]`，不要全局关；
- 依赖审计用 `cargo deny check`（可选）。

## 5. 其它语言

| 语言 | 工具 | minimal |
|------|------|---------|
| Shell | ShellCheck | `shellcheck **/*.sh` |
| Ruby | RuboCop | `rubocop` |
| Java / Kotlin | Checkstyle / detekt | 项目现有官方配置 |
| C / C++ | clang-tidy | 项目 `compile_commands.json` |
| C# | dotnet format / Roslyn analyzers | `dotnet format --verify-no-changes` |

其它语言先接项目已有官方 Lint；没有就只做注释门禁，不硬造规则。

## 6. CI 顺序

~~~text
1. 语言原生 lint
2. 类型检查
3. 注释门禁：aw.py lint comments --staged（pre-commit）
4. 相关测试
5. 构建
~~~

CI 跑全量 lint；pre-commit 只跑改动面，避免每次提交扫全仓。

## 7. 禁止

- 为了通过检查删除/放宽已有规则；
- 同一语言维护两份 Lint 配置；
- 把规则列表复制进 aw.py；
- 在 CI 和本地用不同版本的工具；
- 用正则替代语言原生解析器做注释删除。

工具版本固定在 CI/容器或 lockfile 里；规则变更走 PR。