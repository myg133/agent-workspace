# Lint profiles

项目只保留一份语言生态配置，不复制规则进 aw.py。先 minimal（官方默认+编译/类型+必要安全），核心服务/发布/已清存量再 strict（加安全、异步、边界、panic）。CI/容器/lockfile 固定版本，与本地一致；规则走 PR，不放宽、不用正则删注释。

- JS/TS：ESLint 配 `@eslint/js` 的 `js.configs.recommended`、`typescript-eslint` 的 `tseslint.configs.recommended`、`no-eval`/`no-new-func` 为 error；strict 加 `recommendedTypeChecked`、`no-floating-promises`、`no-misused-promises`、`consistent-type-imports`；边界 `no-restricted-imports`。执行 `npx eslint .`、`npx prettier --check .`。
- Python：`pyproject.toml` `[tool.ruff]` 的 `line-length = 100`、`target-version = "py310"`；`[tool.ruff.lint]` minimal `select = ["E4", "E7", "E9", "F"]`；strict `select = ["E", "F", "I", "B", "UP", "S", "SIM", "RUF"]`（S=bandit；测试可 per-file ignore S101，勿全局关）。公开 API docstring 由项目定；边界 import-linter。执行 `ruff check .`、`ruff format --check .`、`mypy .` 或 `pyright`。
- Go：`.golangci.yml` 按当前 schema 开 `errcheck, govet, ineffassign, staticcheck, unused`；strict 加 `gosec, bodyclose, errorlint, revive, gocritic, depguard`。执行 `gofmt -l .`、`go vet ./...`、`golangci-lint run`。
- Rust minimal：rustfmt/clippy/sccache/cargo-sweep，命令、缓存、安全与契约见 [开发规范](dev-standards.md)；CI 缓存 SCCACHE_DIR + target。strict：`cargo clippy --all-targets --locked -- -D warnings -W clippy::undocumented_unsafe_blocks -W clippy::unwrap_used -W clippy::expect_used`；测试可模块级 `#![allow(clippy::unwrap_used)]`，勿全局关。依赖审计可选 `cargo deny check`。
- ShellCheck `shellcheck **/*.sh`；Ruby `rubocop`；Java/Kotlin Checkstyle/detekt 官方配置；C/C++ clang-tidy 用 `compile_commands.json`；C# dotnet format/Roslyn：`dotnet format --verify-no-changes`。其他用已有官方 Lint，无则只做注释门禁。

顺序：原生 lint → 类型 → `aw.py lint comments --staged`（pre-commit）→ 相关测试 → 构建。CI 全量 lint，pre-commit 仅改动面。
