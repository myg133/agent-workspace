# aw-wake (v0.2.0)

`aw-wake` 是用于把 **Antigravity CLI（`agy`）** 接入 `agent-workspace`（2.13.0+）的可移植插件，提供：

- **零 token 轮询的空闲消息唤醒**：后台 `wait_wake.py` 监听 `.aw/wake/<agent>.json`，新消息到达时退出并自动唤醒 `agy`。
- **回合结束漏消息保护 + 持续待命自动重挂提醒**：由 `Stop` hook 负责。
- **子 Agent 越权拦截 & 主会话自动注入 `AW_SESSION_ID`**：由 `PreToolUse` hook 负责（不会把 `AW_AGENT_TOKEN` 写入命令历史/日志）。
- **并发角色隔离启动器 `aw-agy`**：默认使用 `--no-server` 启动独立 LS/MCP 进程。
- **可移植 MCP 包装器 `aw-mcp-agy.sh`**：自动探测本机 `python3` 与 `agent-workspace` scripts 目录。

## 前置依赖

1. 已安装 `agy` CLI 和 Python 3
2. 已安装 `agent-workspace`（2.13.0+）skill 到以下任意位置之一（或通过 `AW_SKILL_SCRIPTS` 指定 `scripts/` 目录）：
   - `~/.gemini/config/skills/agent-workspace/scripts`
   - `~/.codex/skills/agent-workspace/scripts`
   - `~/.agents/skills/agent-workspace/scripts`
3. 若上游 `agent-workspace` 尚未合入 Antigravity 会话变量兼容补丁（`ANTIGRAVITY_CONVERSATION_ID` / `ANTIGRAVITY_ROOT_CONVERSATION_ID`），请在安装时加上 `--apply-patch`。

## 安装

```bash
# 默认安装到 ~/.gemini/config/plugins/aw-wake，并软链 ~/.local/bin/aw-agy
./install.sh

# 若检测到 agent-workspace 缺少 ANTIGRAVITY_* 兼容代码，自动打补丁
./install.sh --apply-patch

# 自定义安装路径 / 跳过单测
./install.sh --target ~/.gemini/config/plugins/aw-wake --bin-dir ~/.local/bin --skip-tests

# 卸载
./install.sh --uninstall
```

安装脚本会自动：
- 复制插件文件（排除 `__pycache__` 和 `.DS_Store`）
- 赋予脚本可执行权限，并创建 `$BIN_DIR/aw-agy -> <target>/scripts/aw-agy.sh` 软链
- 检查 `agent-workspace` 是否已包含 `ANTIGRAVITY_*` 支持（未包含时提示或随 `--apply-patch` 自动打补丁）
- 运行 `agy plugin validate`（若本机存在 `agy`）和单元测试

## 使用

```bash
# 1. 在包含 .aw/ 的仓库目录启动绑定身份的隔离会话
aw-agy alice-ba-1 ba
# 或指定仓库
aw-agy alice-ba-1 ba --repo /path/to/repo

# 2. 在会话内输入 /aw-wake 进入零 token 空闲待命

# 3. 查看状态 / 路由检查 / 退出待命
python3 ~/.gemini/config/plugins/aw-wake/scripts/wait_wake.py --status
python3 ~/.gemini/config/plugins/aw-wake/scripts/wait_wake.py --check
python3 ~/.gemini/config/plugins/aw-wake/scripts/wait_wake.py --standby-off
```

常用环境变量：

- `AW_SKILL_SCRIPTS`：显式指定 `agent-workspace/skills/agent-workspace/scripts` 路径
- `AW_PYTHON_BIN`：显式指定 `python3` 可执行文件
- `AW_WAKE_DISABLE=1`：单会话禁用整套插件
- `AW_WAKE_STOP_HOOK=0`：仅禁用 `Stop` hook
- `AW_WAKE_PRETOOL_HOOK=0`：仅禁用 `PreToolUse` hook
- `AW_WAKE_AUTO_REARM=0`：禁用持续待命自动重挂提醒
- `AW_WAKE_SAFE_PROMPT=0`：唤醒提示中展示发件人/类型/主题（默认为 `1`，仅展示数量与 ID）

## 打包分发

在插件父目录下排除缓存文件打包：

```bash
tar --exclude='__pycache__' --exclude='.DS_Store' \
  -czf aw-wake-v0.2.0.tar.gz \
  -C ~/.gemini/config/plugins aw-wake
```

同事解压后执行：

```bash
tar -xzf aw-wake-v0.2.0.tar.gz
cd aw-wake && ./install.sh --apply-patch
```
