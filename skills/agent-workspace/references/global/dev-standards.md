# 开发规范：无注释、原生 Lint、边界

> 默认不写注释。注释不是设计文档，也不是给下一个 Agent 的留言。
> 意图用命名、类型、测试和小函数表达；解释不了就说明代码结构有问题。

## 1. 默认规则

- 新增/修改代码不写解释性注释；
- 禁止 TODO / FIXME / XXX / 注释掉的代码；
- 禁止“临时补丁说明”“下次再改”“给下一位 Agent 提醒”；
  固定报错口径：`禁止用注释解释临时补丁或提醒下一个 Agent，请通过命名、类型或测试表达意图并直接修复根因。`
- 禁止把说明塞进未使用变量、无用字符串或空 docstring 来绕过检查；
- 临时补丁直接修根因；暂时不能修的，开 issue/ADR，不写注释；
- 公开 API 的 docstring 只在项目已有文档生成或契约要求时保留，且只写契约，不写实现叙述。

## 2. 必须保留的注释

这些不是“解释”，删了会改变语义或构建：

- 首行 shebang；
- Python 第 1/2 行编码声明；
- Go 的 `//go:`、`//+build`、`//export`、`//line`，以及 `import "C"` 前的 cgo 前言；
- TypeScript 的 `/// <reference`；
- Rust 的 `///` / `//!` 公开 API 文档注释，以及 unsafe 前的 `// SAFETY:`；
- 法律要求的 license/copyright header。

## 3. 删注释的方法

- 用该语言官方词法/语法接口取注释字节区间，从后往前删；
- 禁止正则、整行替换、整文件重排；
- 每删一个文件，立刻用同一解析器再解析；失败还原该文件；
- 每批后编译该批包；全部完成后跑原构建；失败撤回最后一批，不手工改逻辑。

存量代码默认只列清单，不擅自全仓清理。用户明确要求清存量时，按模块分批，每批验构建。

## 4. 语言对应

| 语言 | Lint | 注释解析 | 备注 |
|------|------|----------|------|
| JS / TS | ESLint（官方推荐配置） | 项目已安装的 TypeScript 或 Babel | 不用 `removeComments: true`；JSX/TSX 的 `{/* ... */}` 连外层空 `{}` 一起删；打开未使用变量规则 |
| Python | Ruff | `tokenize` 删 `#` 注释；`ast` 处理单独成句字符串 | 删完用 `compile` 复核；赋给变量/传参/返回值的字符串保留 |
| Go | golangci-lint | `go/parser` 取注释区间 | 跳过编译指令；删完 `ParseFile` 复核 |
| Rust | `cargo clippy` + `cargo fmt --check` | `rustc`/`syn` 或嵌套块扫描 | `///` / `//!` 只作公开 API 文档；`// SAFETY:` 用于 unsafe；`/* */` 可嵌套 |
| 其它 | 项目现有官方 Lint | 标准库词法器按区间删 | 没有词法器就跳过并说明，不硬删 |

空项目或新建后端：接入该语言 **1 个官方 Lint**，不新增第二份配置。老项目已有 Lint 只追加规则，不升级大版本、不搬目录。

完整 minimal / strict 配置见 [lint-profiles.md](lint-profiles.md)。

### 4.1 Rust

- `cargo fmt --check` + `cargo clippy --all-targets -- -D warnings`；
- 默认不写实现注释；`///` / `//!` 只写公开 API 契约；
- 所有 `unsafe` / `transmute` 必须限定在封装层，并在紧邻位置写 `// SAFETY:` 说明不变量；
- `unwrap` / `expect` 只在能证明不变量时使用，否则返回 `Result`；
- `/* ... */` 支持嵌套，删除时按嵌套深度成对处理。

### 4.2 Rust 构建缓存

所有 Rust 构建必须启用 sccache，并定期用 cargo-sweep 清理过期产物：

~~~bash
# 一次性安装（版本按项目 CI 固定）
cargo install sccache --locked
cargo install cargo-sweep --locked

export RUSTC_WRAPPER=sccache
export SCCACHE_DIR="$HOME/.cache/sccache"

# 构建前清理超过 7 天的 target 产物；不要和正在跑的 build 并行
cargo sweep --time 7

cargo build --locked
cargo clippy --all-targets --locked -- -D warnings
sccache --show-stats
~~~

- Windows：`$env:RUSTC_WRAPPER="sccache"`；
- 也可以在 Cargo 配置里写死：

~~~toml
[build]
rustc-wrapper = "sccache"
~~~

- CI 必须缓存 `SCCACHE_DIR`（以及需要的 `target`），缓存 key 带 Rust 版本 + `Cargo.lock`；
- 缓存里禁止放密钥、token、生产配置；
- `cargo-sweep` 的 `--time` 按项目定，默认 7 天；不要让清理和构建并行；
- 不要用 `cargo clean` 代替 sweep，否则每次全量重建；
- sccache 启动/命中失败时，构建应失败并暴露日志，不要静默退回无缓存。


## 5. 高危 API

默认只准备三类，例外目录之外才算违规：

- `eval`、`exec`、`new Function`；
- 把错误扔掉：`except: pass`、空 `catch`、显式丢掉的 `err`；
- 用来拖时间的 `sleep` / `time.Sleep`。

例外目录用仓库里已经负责底层封装的目录，不把业务代码搬进去换通过。已有命中先列清单，未要求清零时不改、不设为失败。

## 6. 目录边界

一对目录只在**本来就互不引用**时才加规则：任一边 import 另一边都失败。

- 先数两边 import；已有一边引用就不要加，也不要搬代码；
- 继续用现有目录名；
- 空项目/新建后端只建两个名字能说明职责的目录；
- 不要手写扫描器，用现有 Lint 的 import 规则。

## 7. 检查与钩子

- 新代码必须过：语言原生 Lint + 类型检查 + 原构建 + 相关测试；
- 注释检查：`aw.py lint comments [paths...]`；只查本次改动用 `--staged`；
- 安装 pre-commit：`aw.py hook install --pre-commit`；查看：`aw.py hook status --pre-commit`；
- workspace 钩子装在 workspace 仓库；single 钩子装在 `code_root` 的 git 仓库；
- 不放宽/删除已有 Lint 规则来通过；只有用户明确要求才追加规则；
- 检查接到“写完必须跑”的位置：项目 pre-commit，或 Agent 的 stop/subagentStop hook；
- 现有 hook 只追加，不覆盖；命中用非零退出拒绝提交；
- 没有结束钩子的工具，靠 pre-commit 兜底；
- 不要在检查还没跑通时先装会拦住所有修改的钩子。

## 8. 与测试预算的关系

无注释不等于无文档、无测试。测试仍然按 [testing.md](testing.md) 的风险预算：
目标测试 + related 通过即停；不为覆盖率补测试。
